#!/usr/bin/env bash
# CI-only (ubuntu runner): run the freshly built georhizome-core:ci image against
# native host Python services and drive the Japanese E2E against it.
# NEVER run locally (D-14): heavy installs and model downloads belong on the runner.
#
# D-15 exception (CI-only): the container runs with `--network host` and
# `--add-host host.docker.internal:127.0.0.1` so the UNCHANGED shipped URLs
# (host.docker.internal in server/.env and config/app_config.json) resolve to the
# runner loopback, where the services listen on 127.0.0.1. No shipped file is
# modified; CLAUDE.md's ban on 127.0.0.1 as a container->host URL still holds for
# shipped code/config.
#
# No registry credentials are used: the image is built locally (load: true).
set -euo pipefail

REPO="$(builtin cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE="${GR_CORE_IMAGE:-georhizome-core:ci}"
GR="$HOME/.georhizome"
SRC="$GR/source"
MODELS_DIR="$GR/storage/models"
LOGS="$GR/logs"
OUT_DIR="${GR_CORE_OUT_DIR:-$REPO}"
PORTS="8000 8001 8002 8003 8004"

mkdir -p "$SRC" "$MODELS_DIR" "$LOGS" "$GR/storage/hotdir" "$GR/storage/outputs"

kill_port() {
  # shellcheck disable=SC2046
  lsof -ti:"$1" 2> /dev/null | xargs -r kill -9 2> /dev/null || true
}

cleanup() {
  rc=$?
  # Step 8 (compose lifecycle, 17-05) saves these before replacing the container.
  if [ -z "${CORE_LOGS_SAVED:-}" ]; then
    docker logs georhizome-core > "$OUT_DIR/core-container.log" 2>&1 || true
    mkdir -p "$OUT_DIR/ocr-docs"
    docker cp georhizome-core:/app/server/storage/documents/custom-documents/. "$OUT_DIR/ocr-docs/" > /dev/null 2>&1 || true
  fi
  docker rm -f georhizome-core > /dev/null 2>&1 || true
  for p in $PORTS; do kill_port "$p"; done
  exit "$rc"
}
trap cleanup EXIT

wait_http() { # name url deadline_seconds
  local name="$1" url="$2" deadline="$3" i
  for ((i = 0; i < deadline; i += 5)); do
    if curl -fsS -m 5 -o /dev/null "$url"; then
      echo "[OK] $name ready ($url)"
      return 0
    fi
    sleep 5
  done
  echo "[FAIL] $name not ready within ${deadline}s ($url)" >&2
  for f in "$LOGS"/*.log; do
    [ -f "$f" ] && { echo "--- tail $f"; tail -n 40 "$f"; }
  done
  docker logs --tail 60 georhizome-core 2>&1 || true
  return 1
}

# 1. Installed-style source copy (mirrors install.sh layout; keeps the checkout clean).
rsync -a --delete --exclude '.git' --exclude 'node_modules' --exclude '.venv' \
  --exclude 'georhizome-ai-source/frontend/dist' "$REPO"/ "$SRC"/
rm -rf "$SRC/models"
ln -s "$MODELS_DIR" "$SRC/models"

# 2. venv + CPU torch + pinned packages (pin list read from the parity checker, not retyped).
PYTHON_BIN="$(command -v python3.12 || command -v python3)"
"$PYTHON_BIN" -m venv "$SRC/.venv"
VPY="$SRC/.venv/bin/python3"
"$VPY" -m pip install --upgrade pip
"$VPY" -m pip install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 \
  --index-url https://download.pytorch.org/whl/cpu
# The abetlen CPU index wheel for linux_x86_64 is built against musl (libc.musl-x86_64.so.1
# missing on glibc runners), so build the pinned sdist from source here (portable CPU build).
CMAKE_ARGS="-DGGML_NATIVE=OFF" "$VPY" -m pip install "llama-cpp-python[server]==0.3.19" \
  --no-binary llama-cpp-python
mapfile -t OTHER_PINS < <(python3 - "$REPO/scripts" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import check_installer_parity as c
for p in c.PINS:
    if not p.startswith(("torch", "llama-cpp-python")):
        print(p)
PY
)
"$VPY" -m pip install "${OTHER_PINS[@]}" fastapi uvicorn psutil pyyaml

# 3. Env file for the container (shipped host.docker.internal URLs, unchanged) + models.
HELPER="$SRC/installers/georhizome_setup.py"
SERVER_ENV="$SRC/georhizome-ai-source/server/.env"
"$VPY" "$HELPER" write-env --env "$SERVER_ENV"
"$VPY" "$HELPER" migrate --env "$SERVER_ENV"
"$VPY" "$HELPER" download --models-dir "$MODELS_DIR"

# 4. Native services on 127.0.0.1 (as start_georhizome.command).
(builtin cd "$GR" && {
  nohup "$VPY" "$SRC/services/local_bge_server.py" > "$LOGS/bge.log" 2>&1 &
  nohup "$VPY" "$SRC/services/local_reranker_server.py" > "$LOGS/reranker.log" 2>&1 &
  nohup "$VPY" "$SRC/services/local_sparse_server.py" > "$LOGS/sparse.log" 2>&1 &
  nohup "$VPY" "$SRC/services/hardware_server.py" > "$LOGS/hardware.log" 2>&1 &
  LLM_PATH="$("$VPY" "$HELPER" llm-path --models-dir "$MODELS_DIR")"
  LLM_ARGS="$("$VPY" "$HELPER" llm-args)"
  # shellcheck disable=SC2086  # fixed allow-listed flags from the helper
  nohup "$VPY" -m llama_cpp.server --model "$LLM_PATH" $LLM_ARGS --n_gpu_layers -1 \
    --port 8003 --host 127.0.0.1 > "$LOGS/chat.log" 2>&1 &
})
wait_http embedder http://127.0.0.1:8000/health 300
wait_http reranker http://127.0.0.1:8001/health 300
wait_http sparse http://127.0.0.1:8004/health 300
wait_http hardware http://127.0.0.1:8002/hardware/status 300
wait_http chat http://127.0.0.1:8003/v1/models 600

# 5. Container: same mounts/env as the installed compose file; CI-only network exception (D-15).
# Runner uid differs from the image's uid 1000; open the bind mounts for CI.
chmod -R a+rwX "$GR/storage"
chmod a+rw "$SERVER_ENV"
# config/*.json are written 0600 by the host helper; the container uid must read them.
chmod -R a+rX "$SRC/config"
docker run -d --name georhizome-core \
  --network host --add-host host.docker.internal:127.0.0.1 \
  -v "$GR/storage:/app/server/storage" \
  -v "$GR/storage/hotdir:/app/collector/hotdir" \
  -v "$GR/storage/outputs:/app/collector/outputs" \
  -v "$SRC/config:/config" \
  -v "$SERVER_ENV:/app/server/.env" \
  -e NODE_ENV=production \
  -e STORAGE_DIR=/app/server/storage \
  -e HARDWARE_SERVER_URL=http://host.docker.internal:8002 \
  "$IMAGE"
wait_http "core server" http://127.0.0.1:3001/api/ping 300

# 6. OCR packages in the container (as start_georhizome.bat did; the pipeline does not need the extra package).
docker exec georhizome-core pip3 install --break-system-packages \
  PyMuPDF==2.2 pymupdf4llm==2.2 pytesseract==0.3.13

# 7. E2E.
node "$REPO/scripts/ci/e2e_japanese.mjs" --base http://127.0.0.1:3001 --warm-requests 3 \
  --out "$OUT_DIR/core-e2e.json"

# 7b. Phase 19: Knowledge Sync round trip against real GitHub releases (GITHUB_TOKEN).
# CI-only overrides go into the INSTALLED config copy (mounted at /config), never the
# checkout: unique per-run catalog prefix/tag, this repo, and ghs_ accepted as a PAT
# prefix. The shipped config is restored before the compose lifecycle.
if [ "${GR_KS_ROUNDTRIP:-}" = "1" ]; then
  : "${GITHUB_TOKEN:?GR_KS_ROUNDTRIP=1 needs GITHUB_TOKEN}"
  APP_CFG="$SRC/config/app_config.json"
  cp -p "$APP_CFG" "$OUT_DIR/app_config.shipped.json"
  python3 - "$APP_CFG" << 'PY2'
import json, os, sys
p = sys.argv[1]
base = f"ks-ci-{os.environ['GITHUB_RUN_ID']}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"
cfg = json.load(open(p, encoding="utf-8"))
ks = cfg.setdefault("knowledge_sync", {})
ks["catalog_tag_prefix"] = f"{base}-catalog-"
ks["catalog_release_tag"] = f"{base}-catalog-0001"
ks["repo"] = os.environ["GITHUB_REPOSITORY"]
ks["pat_prefixes"] = sorted(set(ks.get("pat_prefixes") or ["ghp_", "github_pat_"]) | {"ghs_"})
with open(p, "w", encoding="utf-8") as f:
    json.dump(cfg, f, ensure_ascii=False, indent=2)
print(f"[ks-rt] CI knowledge_sync overrides: prefix={ks['catalog_tag_prefix']} repo={ks['repo']}")
PY2
  docker exec georhizome-core node -e 'const c=require("/app/server/utils/knowledgeSync/config");console.log("[ks-rt] container pat_prefixes="+JSON.stringify(c.getPatPrefixes())+" prefix="+c.getKnowledgeSyncConfig().catalog_tag_prefix)' || true
  ks_rc=0
  node "$REPO/scripts/ci/knowledge_sync_roundtrip.mjs" --base http://127.0.0.1:3001 \
    --config "$APP_CFG" --out "$OUT_DIR/ks-roundtrip.json" \
    --state "$OUT_DIR/ks-roundtrip.state.json" || ks_rc=$?
  cp -p "$OUT_DIR/app_config.shipped.json" "$APP_CFG"
  [ "$ks_rc" -eq 0 ] || { echo "[FAIL] knowledge sync round trip (rc=$ks_rc)" >&2; exit "$ks_rc"; }
fi

# 8. Phase 17-05: real `docker compose` lifecycle with the shipped template while host services run.
if [ "${GR_COMPOSE_LIFECYCLE:-}" = "1" ]; then
  docker logs georhizome-core > "$OUT_DIR/core-container.log" 2>&1 || true
  mkdir -p "$OUT_DIR/ocr-docs"
  docker cp georhizome-core:/app/server/storage/documents/custom-documents/. "$OUT_DIR/ocr-docs/" > /dev/null 2>&1 || true
  CORE_LOGS_SAVED=1
  docker rm -f georhizome-core > /dev/null
  GR_COMPOSE_ART="$OUT_DIR/compose-lifecycle" GR_CORE_IMAGE="$IMAGE" GR_VENV_PY="$VPY" GR_SOURCE_DIR="$SRC" \
    bash "$REPO/scripts/ci/run_compose_lifecycle.sh"
fi
