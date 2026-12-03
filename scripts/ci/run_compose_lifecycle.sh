#!/usr/bin/env bash
# CI-only (ubuntu runner): real `docker compose` lifecycle with the SHIPPED compose template.
# Called by run_core_container.sh (GR_COMPOSE_LIFECYCLE=1) after its container E2E, while the
# native host services on 127.0.0.1:8000-8004 are still running.
#   up -d -> E2E (unchanged gates) -> persistence seed -> down -> db still on host -> up -d
#   -> persistence verify -> RestartPolicy "no" (D-01)
# host.docker.internal works here through the CI-only override (D-15); this proves the shipped
# URLs/config, not Docker Desktop routing (Pitfall 7). NEVER run locally (D-14).
set -euo pipefail

REPO="$(builtin cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="${GR_SOURCE_DIR:-$HOME/.georhizome/source}"
VPY="${GR_VENV_PY:-$SRC/.venv/bin/python3}"
HELPER="$SRC/installers/georhizome_setup.py"
BASE="${GR_CORE_BASE:-http://127.0.0.1:3001}"
ART="${GR_COMPOSE_ART:-$REPO/compose-lifecycle}"
T="$(mktemp -d)"
chmod 755 "$T"
TEMPLATE="$REPO/installers/georhizome-compose.yml"
mkdir -p "$ART"
RESULT="$ART/compose-lifecycle.json"
STAGE="init"
DB="$T/storage/anythingllm.db"

dc() { docker compose --project-directory "$T" -f "$T/docker-compose.yml" -f "$REPO/scripts/ci/compose-ci-override.yml" "$@"; }

finish() {
  rc=$?
  dc logs --no-color > "$ART/compose-container.log" 2>&1 || true
  dc down > /dev/null 2>&1 || true
  printf '{"ok": %s, "stage": "%s", "note": "host.docker.internal via CI-only host-network mapping (D-15): proves shipped URLs/config, not Docker Desktop routing"}\n' \
    "$([ "$rc" -eq 0 ] && echo true || echo false)" "$STAGE" > "$RESULT"
  exit "$rc"
}
trap finish EXIT

wait_ping() {
  local i
  for ((i = 0; i < 300; i += 5)); do
    if curl -fsS -m 5 -o /dev/null "$BASE/api/ping"; then echo "[OK] core ready ($1)"; return 0; fi
    sleep 5
  done
  echo "[FAIL] core not ready ($1)" >&2
  dc logs --no-color --tail 80 >&2 || true
  return 1
}

# 1. Install-style layout (%USERPROFILE%\.georhizome) with the template copied unmodified.
STAGE="layout"
mkdir -p "$T/storage/hotdir" "$T/storage/outputs" "$T/source/georhizome-ai-source/server"
cp "$TEMPLATE" "$T/docker-compose.yml"
cmp "$TEMPLATE" "$T/docker-compose.yml"   # installers/georhizome-compose.yml, byte-identical
cp -a "$SRC/config" "$T/source/config"
"$VPY" "$HELPER" write-env --env "$T/source/georhizome-ai-source/server/.env"
grep -q 'host.docker.internal' "$T/source/georhizome-ai-source/server/.env"
chmod -R a+rwX "$T/storage"
chmod a+rw "$T/source/georhizome-ai-source/server/.env"
chmod -R a+rX "$T/source/config"

# 2. First start + OCR packages (as the launcher does) + the existing Japanese E2E (unchanged gates).
STAGE="up1"
dc up -d
wait_ping "first up"
docker exec georhizome-core pip3 install --break-system-packages \
  PyMuPDF==2.2 pymupdf4llm==2.2 pytesseract==0.3.13
STAGE="e2e"
node "$REPO/scripts/ci/e2e_japanese.mjs" --base "$BASE" --warm-requests 3 --out "$ART/compose-e2e.json"

# 3. Seed a workspace + chat, then record the host DB file.
STAGE="seed"
node "$REPO/scripts/ci/persistence_check.mjs" --phase seed --state "$ART/persistence_state.json" --base "$BASE"
test -f "$DB"
MTIME_BEFORE="$(stat -c %Y "$DB")"

# 4. Stop: container gone, bind-mounted DB stays on the host.
STAGE="down"
sleep 1
RESTART_AT="$(date +%s)"
dc down
if [ -n "$(docker ps -aq --filter 'name=^georhizome-core$')" ]; then echo "[FAIL] container still present after down" >&2; exit 1; fi
test -f "$DB"
[ "$MTIME_BEFORE" -le "$RESTART_AT" ] || { echo "[FAIL] db mtime $MTIME_BEFORE after restart $RESTART_AT" >&2; exit 1; }
echo "[OK] down: container removed, $DB kept (mtime $MTIME_BEFORE <= $RESTART_AT)"

# 5. Start again and verify persistence.
STAGE="up2"
dc up -d
wait_ping "second up"
STAGE="verify"
node "$REPO/scripts/ci/persistence_check.mjs" --phase verify --state "$ART/persistence_state.json" --base "$BASE"

# 6. D-01: the container must not auto-start with Docker.
STAGE="restart-policy"
POLICY="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' georhizome-core)"
[ "$POLICY" = "no" ] || { echo "[FAIL] RestartPolicy $POLICY, expected \"no\"" >&2; exit 1; }
echo "[OK] RestartPolicy no"
STAGE="done"
