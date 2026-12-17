#!/usr/bin/env python3
"""GeoRhizome installer/launcher helper (macOS, Linux, Windows). Run with the venv python.

  georhizome_setup.py download   --models-dir DIR   pre-download the default models (embedder, reranker, LLM, pinned sparse,
                                                     then the optional vision model + llama.cpp: failures there only WARN, rc 0)
  georhizome_setup.py llm-path   --models-dir DIR   print the GGUF path the launcher serves on :8003
  georhizome_setup.py write-env  --env PATH          create server/.env if missing (UTF-8, no BOM)
  georhizome_setup.py llm-args [--degrade]           print llama_cpp.server flags for this machine's RAM tier
  georhizome_setup.py migrate    --env PATH          OTA: replace legacy default LLM only if still set
  georhizome_setup.py spawn-watchdog --gr DIR [--pid N]
                                                     Windows + macOS: detach a watchdog bound to the launcher
                                                     (Windows: cmd.exe walk; macOS: --pid $$ required)
  georhizome_setup.py startup-cleanup --gr DIR       launcher start: stop a previous launcher (single instance), then kill stale listeners
  georhizome_setup.py watch-launcher --pid N --created T --gr DIR
                                                     Windows + macOS: tear down when the launcher dies (X-close)
  georhizome_setup.py teardown --gr DIR              compose down in DIR + kill LISTENING owners of 8000-8004

Defaults come from config/app_config.json (`llm`, `embedding`, `reranker`) and
config/model_catalog.json; literal fallbacks live in services/core/model_defaults.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.abspath(os.path.join(HERE, ".."))
CONFIG_DIR = os.environ.get("GEORHIZOME_CONFIG_DIR") or os.path.join(SOURCE, "config")
sys.path.insert(0, os.path.join(SOURCE, "services"))

from core import model_defaults as md  # noqa: E402
from core import ram_profile  # noqa: E402
from core import platform_compat as pc  # noqa: E402
from core.platform_compat import IS_APPLE_SILICON  # noqa: E402
import vision_state  # noqa: E402

FALLBACK_EMBEDDER = "cl-nagoya/ruri-v3-310m"
FALLBACK_RERANKER = "cl-nagoya/ruri-v3-reranker-310m"


def _json(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def default_artifacts(config_dir: str = CONFIG_DIR) -> Dict[str, str]:
    cfg = _json(os.path.join(config_dir, "app_config.json"))
    llm = md.default_llm(cfg)
    return {
        "embedding": (cfg.get("embedding") or {}).get("model_name") or FALLBACK_EMBEDDER,
        "embedding_revision": (cfg.get("embedding") or {}).get("revision") or "",
        "reranker": (cfg.get("reranker") or {}).get("model_name") or FALLBACK_RERANKER,
        "reranker_revision": (cfg.get("reranker") or {}).get("revision") or "",
        "llm_repo": llm["repo_id"],
        "llm_file": llm["filename"],
        "llm_revision": (cfg.get("llm") or {}).get("revision") or "",
        "sparse": (cfg.get("sparse") or {}).get("model_name") or "",
        "sparse_revision": (cfg.get("sparse") or {}).get("revision") or "",
    }


def _write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:  # utf-8 = no BOM
        f.write(text)
    os.replace(tmp, path)


def gguf_shards(filename: str) -> List[str]:
    """All shard names of a split GGUF ("x-00001-of-00002.gguf"); [filename] when not split."""
    m = re.match(r"^(.*)-00001-of-(\d{5})\.gguf$", filename)
    if not m:
        return [filename]
    n = int(m.group(2))
    return [f"{m.group(1)}-{i:05d}-of-{m.group(2)}.gguf" for i in range(1, n + 1)]


def cmd_download(models_dir: str) -> int:
    from huggingface_hub import hf_hub_download, snapshot_download

    a = default_artifacts()
    for key in ("embedding", "reranker", "llm"):
        if not a[f"{key}_revision"]:
            print(f"[ERROR] config {key}.revision missing", file=sys.stderr)
            return 1
    os.makedirs(models_dir, exist_ok=True)
    try:
        print(f"-> Embedder: {a['embedding']} @ {a['embedding_revision']} (HF cache)", flush=True)
        snapshot_download(a["embedding"], revision=a["embedding_revision"])
        print(f"-> Reranker: {a['reranker']} @ {a['reranker_revision']} (HF cache)", flush=True)
        snapshot_download(a["reranker"], revision=a["reranker_revision"])
        print(f"-> LLM: {a['llm_repo']} @ {a['llm_revision']} / {a['llm_file']} -> {models_dir}", flush=True)
        for f in gguf_shards(a["llm_file"]):
            hf_hub_download(repo_id=a["llm_repo"], filename=f, local_dir=models_dir, revision=a["llm_revision"])
    except Exception as e:  # noqa: BLE001
        print(f"[ERROR] pinned model download failed: {e}", file=sys.stderr)
        return 1
    path = os.path.join(models_dir, a["llm_file"])
    if not os.path.isfile(path):
        print(f"[ERROR] LLM file missing after download: {path}", file=sys.stderr)
        return 1
    if not a["sparse"] or not a["sparse_revision"]:
        print("[ERROR] config sparse.model_name / sparse.revision missing", file=sys.stderr)
        return 1
    print(f"-> Sparse: {a['sparse']} @ {a['sparse_revision']} (HF cache)", flush=True)
    try:
        snapshot_download(a["sparse"], revision=a["sparse_revision"])
    except Exception as e:  # noqa: BLE001
        print(f"[ERROR] sparse model download failed: {e}", file=sys.stderr)
        return 1
    # Optional image understanding (R3): never changes the exit code.
    try:
        download_vision(models_dir)
    except Exception as e:  # noqa: BLE001 - belt and braces: vision must not fail the install
        print(f"[WARN] vision step failed: {e}", flush=True)
    return 0


# ── Vision (phase 21, D4/D17, R3): optional model + mmproj + pinned llama.cpp ──────────
VISION_SKIP_ENVS = ("CI", "GITHUB_ACTIONS", "GEORHIZOME_SKIP_VISION")
VISION_FALLBACK_TIMEOUT_S = 900  # per attempt, same as Save-Download in install.ps1
VISION_FALLBACK_RETRIES = 3
VISION_ASSET_KEYS = {"windows": "win-cpu-x64", "macos_arm64": "macos-arm64", "linux_x64": "ubuntu-x64"}
VISION_FALLBACK_RELEASE_URL = "https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{name}"


def vision_skipped(env: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Name of the env var that skips the vision step (CI / explicit opt-out), else None."""
    env = os.environ if env is None else env
    for k in VISION_SKIP_ENVS:
        if str(env.get(k, "")).strip().lower() not in ("", "0", "false", "no"):
            return k
    return None


def platform_key() -> Optional[str]:
    """Key into vision.llama_cpp_asset_sha256 for this machine, None if no pinned build exists."""
    if pc.IS_WINDOWS:
        return "windows" if platform.machine().lower() in ("amd64", "x86_64") else None
    if sys.platform == "darwin":
        return "macos_arm64" if platform.machine().lower() in ("arm64", "aarch64") else None
    if sys.platform.startswith("linux"):
        return "linux_x64" if platform.machine().lower() in ("x86_64", "amd64") else None
    return None


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _timeboxed(fn: Callable[[], Any], seconds: float) -> Any:
    """Run fn in a daemon thread; raise TimeoutError when it overruns (per-attempt time box)."""
    box: Dict[str, Any] = {}

    def run() -> None:
        try:
            box["ok"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["err"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"timed out after {int(seconds)} s")
    if "err" in box:
        raise box["err"]
    return box.get("ok")


def _retry(label: str, fn: Callable[[], Any], retries: int) -> bool:
    for attempt in range(1, retries + 1):
        try:
            fn()
            return True
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] vision {label}: attempt {attempt}/{retries} failed: {e}", flush=True)
            if attempt < retries:
                time.sleep(min(5.0 * attempt, 15.0))
    return False


def fetch_verified(url: str, dest: str, sha256: str, timeout_s: float, opener: Optional[Callable[..., Any]] = None) -> None:
    """HTTPS GET to ``dest`` (temp + replace), sha256 verified BEFORE the file is kept. No auth headers."""
    tmp = dest + ".part"
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    h = hashlib.sha256()
    deadline = time.monotonic() + timeout_s
    req = urllib.request.Request(url, headers={"User-Agent": "georhizome-installer"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=60) as r, open(tmp, "wb") as out:
            for chunk in iter(lambda: r.read(1024 * 1024), b""):
                if time.monotonic() > deadline:
                    raise TimeoutError(f"download exceeded {int(timeout_s)} s")
                h.update(chunk)
                out.write(chunk)
        if h.hexdigest() != sha256:
            raise ValueError(f"sha256 mismatch for {os.path.basename(dest)}: expected {sha256}, got {h.hexdigest()}")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _norm_name(name: str) -> str:
    n = name.replace("\\", "/")
    while n.startswith("./"):
        n = n[2:]
    return n


def _inside(dest: str, target: str) -> bool:
    root = os.path.normpath(dest)
    t = os.path.normpath(target)
    return t == root or t.startswith(root + os.sep)


def _safe_member(dest: str, name: str) -> str:
    """Absolute target for an archive member; ValueError on absolute paths or traversal."""
    norm = _norm_name(name)
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm) or ".." in norm.split("/"):
        raise ValueError(f"unsafe path in archive: {name!r}")
    target = os.path.normpath(os.path.join(dest, norm))
    if not _inside(dest, target):
        raise ValueError(f"unsafe path in archive: {name!r}")
    return target


def _common_top(names: List[str]) -> str:
    """The single wrapper directory every member lives in, else ''."""
    norm = [_norm_name(n) for n in names if _norm_name(n).strip("/")]
    tops = {n.split("/", 1)[0] for n in norm}
    if len(tops) != 1:
        return ""
    top = next(iter(tops))
    # Real tarballs list the wrapper itself ("llama-b12977/") as a directory member.
    if all("/" in n.rstrip("/") or n.rstrip("/") == top for n in norm) and any("/" in n.rstrip("/") for n in norm):
        return top
    return ""


def _strip_top(name: str, top: str) -> str:
    rel = _norm_name(name)
    if top and rel.startswith(top + "/"):
        rel = rel[len(top) + 1:]
    elif top and rel.rstrip("/") == top:
        return ""
    return rel


def extract_archive(archive: str, dest: str) -> None:
    """Extract a zip/tar.gz into ``dest`` (created), rejecting traversal and escaping symlinks;
    a single wrapper directory is stripped."""
    os.makedirs(dest, exist_ok=True)
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            top = _common_top([i.filename for i in infos])
            for info in infos:
                _safe_member(dest, info.filename)  # validate the raw name first
                rel = _strip_top(info.filename, top)
                if not rel:
                    continue
                target = _safe_member(dest, rel)
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
        return
    with tarfile.open(archive) as t:
        members = t.getmembers()
        top = _common_top([m.name for m in members])
        for m in members:
            _safe_member(dest, m.name)
            rel = _strip_top(m.name, top)
            if not rel:
                continue
            target = _safe_member(dest, rel)
            if m.isdir():
                os.makedirs(target, exist_ok=True)
            elif m.issym():
                link = m.linkname
                if os.path.isabs(link) or not _inside(dest, os.path.join(os.path.dirname(target), link)):
                    raise ValueError(f"symlink escapes the archive root: {m.name!r} -> {link!r}")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if os.path.lexists(target):
                    os.remove(target)
                os.symlink(link, target)
            elif m.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = t.extractfile(m)
                if src is None:
                    continue
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, (m.mode & 0o777) | 0o600)
            else:
                raise ValueError(f"unsupported archive member type: {m.name!r}")


def llama_cpp_asset(cfg: Dict[str, Any], key: str) -> Tuple[str, str, str]:
    """(url, asset name, sha256) for the pinned llama.cpp build of this platform."""
    tag = cfg.get("llama_cpp_tag") or ""
    sha = (cfg.get("llama_cpp_asset_sha256") or {}).get(key) or ""
    names = cfg.get("llama_cpp_asset_names") or {}
    ext = ".zip" if key == "windows" else ".tar.gz"
    name = names.get(key) or f"llama-{tag}-bin-{VISION_ASSET_KEYS[key]}{ext}"
    url = (cfg.get("llama_cpp_release_url") or VISION_FALLBACK_RELEASE_URL).format(tag=tag, name=name)
    return url, name, sha


def install_llama_cpp(cfg: Dict[str, Any], key: str, timeout_s: float, retries: int) -> bool:
    """Download + verify + extract the pinned llama.cpp build into vision.binary_dir. True on success."""
    url, name, sha = llama_cpp_asset(cfg, key)
    if not cfg.get("llama_cpp_tag") or not sha:
        print("[WARN] vision llama.cpp: tag or sha256 not configured; skipping", flush=True)
        return False
    bindir = os.path.expanduser(str(cfg["binary_dir"]))
    exe = "llama-server.exe" if key == "windows" else "llama-server"
    marker = os.path.join(bindir, ".pinned")
    pin = f"{cfg['llama_cpp_tag']} {sha}"
    if os.path.isfile(os.path.join(bindir, exe)) and os.path.isfile(marker) and open(marker, encoding="utf-8").read().strip() == pin:
        print(f"-> llama.cpp {cfg['llama_cpp_tag']} already installed ({bindir})", flush=True)
        return True
    work = bindir + ".dl"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    archive = os.path.join(work, name)
    stage = bindir + ".new"
    try:
        print(f"-> llama.cpp {cfg['llama_cpp_tag']} ({name}) -> {bindir}", flush=True)

        def attempt() -> None:
            _timeboxed(lambda: fetch_verified(url, archive, sha, timeout_s), timeout_s + 30)

        if not _retry("llama.cpp download", attempt, retries):
            return False
        shutil.rmtree(stage, ignore_errors=True)
        try:
            extract_archive(archive, stage)
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] vision llama.cpp extract rejected: {e}", flush=True)
            shutil.rmtree(stage, ignore_errors=True)
            return False
        if not os.path.isfile(os.path.join(stage, exe)):
            print(f"[WARN] vision llama.cpp: {exe} not found in archive", flush=True)
            shutil.rmtree(stage, ignore_errors=True)
            return False
        if key != "windows":
            os.chmod(os.path.join(stage, exe), 0o755)
        with open(os.path.join(stage, ".pinned"), "w", encoding="utf-8") as f:
            f.write(pin + "\n")
        shutil.rmtree(bindir, ignore_errors=True)
        os.replace(stage, bindir)
        return True
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)


def download_vision_models(cfg: Dict[str, Any], models_dir: str, timeout_s: float, retries: int) -> bool:
    """LLM + mmproj at the pinned revision, sha256 verified; a bad file is removed. True when both are present."""
    from huggingface_hub import hf_hub_download

    repo, rev = cfg.get("model_name"), cfg.get("revision")
    if not repo or not rev:
        print("[WARN] vision models: model_name/revision not configured; skipping", flush=True)
        return False
    ok_all = True
    os.makedirs(models_dir, exist_ok=True)
    for fkey, skey in (("llm_file", "llm_sha256"), ("mmproj_file", "mmproj_sha256")):
        fname, want = cfg.get(fkey), cfg.get(skey) or ""
        target = os.path.join(models_dir, fname)
        if want and os.path.isfile(target) and _sha256_file(target) == want:
            print(f"-> Vision: {fname} already present", flush=True)
            continue
        print(f"-> Vision: {repo} @ {rev} / {fname} -> {models_dir}", flush=True)

        def attempt(fname: str = fname, want: str = want, target: str = target) -> None:
            _timeboxed(lambda: hf_hub_download(repo_id=repo, filename=fname, local_dir=models_dir, revision=rev), timeout_s)
            if want:
                got = _sha256_file(target)
                if got != want:
                    os.remove(target)
                    raise ValueError(f"sha256 mismatch for {fname}: expected {want}, got {got}")
            elif not os.path.isfile(target):
                raise FileNotFoundError(target)

        if not _retry(f"model {fname}", attempt, retries):
            if os.path.isfile(target) and want and _sha256_file(target) != want:
                os.remove(target)
            ok_all = False
    return ok_all


def download_vision(models_dir: str, config_dir: str = CONFIG_DIR, env: Optional[Dict[str, str]] = None) -> bool:
    """Whole vision step. Never raises and never fails the install: every problem is a [WARN] (R3)."""
    skipped = vision_skipped(env)
    if skipped:
        print(f"[INFO] vision step skipped ({skipped} is set)", flush=True)
        return False
    try:
        cfg = vision_state.load_vision_config(config_dir)
        timeout_s = float(cfg.get("download_timeout_s") or VISION_FALLBACK_TIMEOUT_S)
        retries = int(cfg.get("download_retries") or VISION_FALLBACK_RETRIES)
        models_ok = download_vision_models(cfg, models_dir, timeout_s, retries)
        key = platform_key()
        if key is None:
            print("[WARN] vision llama.cpp: no pinned build for this platform; image understanding unavailable", flush=True)
            return False
        bin_ok = install_llama_cpp(cfg, key, timeout_s, retries)
        if not (models_ok and bin_ok):
            print("[WARN] image understanding is not fully installed; uploads keep using standard OCR", flush=True)
        return models_ok and bin_ok
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] vision step failed: {e}; uploads keep using standard OCR", flush=True)
        return False


def resolve_llm_file(config_dir: str = CONFIG_DIR) -> str:
    """GGUF filename to serve: active_models generative -> app_config llm -> fallback."""
    cfg = _json(os.path.join(config_dir, "app_config.json"))
    catalog = _json(os.path.join(config_dir, "model_catalog.json"))
    llm = md.default_llm(cfg)
    active = (_json(os.path.join(config_dir, "active_models.json")).get("generative") or {}).get("model_id")
    for cand in (active, llm["model_name"]):
        if not cand or cand in md.legacy_defaults(catalog):
            continue
        if cand.endswith(".gguf"):
            return os.path.basename(cand)
        _, f = md.resolve_generative(cand, None, catalog)
        if f:
            return f
    return llm["filename"]


def cmd_llm_path(models_dir: str) -> int:
    name = resolve_llm_file()
    print(os.path.join(models_dir, gguf_shards(name)[0]))
    missing = [f for f in gguf_shards(name) if not os.path.isfile(os.path.join(models_dir, f))]
    if missing:
        print(f"[ERROR] LLM shard(s) missing: {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


def current_profile(config_dir: str = CONFIG_DIR) -> Dict[str, Any]:
    cfg = _json(os.path.join(config_dir, "app_config.json"))
    return ram_profile.resolve_profile(ram_profile.detect_ram_gb(), IS_APPLE_SILICON, cfg, config_dir)


def token_budget(profile: Dict[str, Any]) -> Dict[str, int]:
    """server/.env token budget: prompt_limit on low-RAM tier, n_ctx otherwise."""
    limit = profile["prompt_limit"] if profile.get("tier") == "low" else profile["n_ctx"]
    return {"GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT": int(limit), "GENERIC_OPEN_AI_MAX_TOKENS": int(profile["max_tokens"])}


def cmd_llm_args(degrade: bool = False, config_dir: str = CONFIG_DIR,
                 models_dir: Optional[str] = None) -> int:
    profile = current_profile(config_dir)
    # Template follows the GGUF the launcher will actually serve (llm-path):
    # its own chat template decides thinking, name patterns are the fallback.
    cfg = _json(os.path.join(config_dir, "app_config.json"))
    llm_file = resolve_llm_file(config_dir)
    ids = ram_profile.active_generative_ids(config_dir) + [llm_file]
    model_path = os.path.join(models_dir, llm_file) if models_dir else None
    profile["chat_template"] = ram_profile.resolve_chat_template(cfg, config_dir, ids, model_path)
    if model_path:
        ram_profile.record_llm_runtime(
            config_dir, model_path, ram_profile.reasoning_applies(cfg, ids, model_path))
    print(ram_profile.cli_join(ram_profile.llm_cli_args(profile, degrade=degrade)))
    return 0


def upsert_env_keys(text: str, values: Dict[str, int]) -> str:
    lines = text.splitlines(keepends=True)
    seen = set()
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        for k, v in values.items():
            if re.match(r"^\s*" + k + r"\s*=", body):
                lines[i] = f"{k}={v}" + line[len(body):]
                seen.add(k)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    for k, v in values.items():
        if k not in seen:
            lines.append(f"{k}={v}\n")
    return "".join(lines)


_CONTAINER_URL_KEYS = ("GENERIC_OPEN_AI_BASE_PATH", "EMBEDDING_BASE_PATH", "HARDWARE_SERVER_URL", "SPARSE_BASE_PATH",
                       "VISION_BASE_PATH")


def sparse_base_path(config_dir: str = CONFIG_DIR) -> str:
    port = (_json(os.path.join(config_dir, "app_config.json")).get("sparse") or {}).get("port") or 8004
    return f"http://host.docker.internal:{int(port)}/v1"


def ensure_sparse_base_path(text: str, config_dir: str = CONFIG_DIR) -> str:
    if re.search(r"^\s*SPARSE_BASE_PATH\s*=", text, re.M):
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + f"SPARSE_BASE_PATH={sparse_base_path(config_dir)}\n"


def vision_base_path(config_dir: str = CONFIG_DIR) -> str:
    port = (_json(os.path.join(config_dir, "app_config.json")).get("vision") or {}).get("port") or 8005
    return f"http://host.docker.internal:{int(port)}"


def ensure_vision_base_path(text: str, config_dir: str = CONFIG_DIR) -> str:
    if re.search(r"^\s*VISION_BASE_PATH\s*=", text, re.M):
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + f"VISION_BASE_PATH={vision_base_path(config_dir)}\n"


def rewrite_container_loopback(text: str) -> str:
    """Rewrite loopback hosts to host.docker.internal on the container URL keys only."""
    pat = re.compile(r"^(\s*(?:" + "|".join(_CONTAINER_URL_KEYS) + r")\s*=.*?)(127\.0\.0\.1|localhost)", re.I)
    out = []
    for line in text.splitlines(keepends=True):
        out.append(pat.sub(r"\1host.docker.internal", line, count=1))
    return "".join(out)


def env_text(config_dir: str = CONFIG_DIR) -> str:
    a = default_artifacts(config_dir)
    budget = token_budget(current_profile(config_dir))
    return "\n".join([
        "LLM_PROVIDER=generic-openai",
        "GENERIC_OPEN_AI_BASE_PATH=http://host.docker.internal:8003/v1",
        "GENERIC_OPEN_AI_API_KEY=sk-local",
        f"GENERIC_OPEN_AI_MODEL_PREF={a['llm_file']}",
        *[f"{k}={v}" for k, v in budget.items()],
        "EMBEDDING_ENGINE=generic-openai",
        "EMBEDDING_BASE_PATH=http://host.docker.internal:8000/v1",
        f"EMBEDDING_MODEL_PREF={a['embedding']}",
        "HARDWARE_SERVER_URL=http://host.docker.internal:8002",
        f"SPARSE_BASE_PATH={sparse_base_path(config_dir)}",
        f"VISION_BASE_PATH={vision_base_path(config_dir)}",
        "VECTOR_DB=lancedb",
        "",
    ])


def cmd_write_env(env_path: str) -> int:
    if os.path.isfile(env_path) and os.path.getsize(env_path) > 0:
        print(f"[INFO] keeping existing {env_path}")
        return 0
    _write_text(env_path, env_text())
    print(f"[INFO] wrote {env_path}")
    return 0


def migrate(env_path: Optional[str], config_dir: str = CONFIG_DIR) -> Dict[str, bool]:
    catalog = _json(os.path.join(config_dir, "model_catalog.json"))
    legacy = md.legacy_defaults(catalog)
    new = default_artifacts(config_dir)["llm_file"]
    out = {"env": False, "active_models": False}
    if env_path and os.path.isfile(env_path):
        with open(env_path, encoding="utf-8-sig") as f:
            original = f.read()
        text, _ = md.migrate_env_text(original, legacy, new)
        text = rewrite_container_loopback(text)
        text = ensure_sparse_base_path(text, config_dir)
        text = ensure_vision_base_path(text, config_dir)
        text = upsert_env_keys(text, token_budget(current_profile(config_dir)))
        if text != original:
            _write_text(env_path, text)
            out["env"] = True
    am_path = os.path.join(config_dir, "active_models.json")
    am = _json(am_path)
    gen = am.get("generative")
    if isinstance(gen, dict) and gen.get("model_id") in legacy:
        gen.update({"model_id": new, "name": new})
        gen.pop("pid", None)
        gen.pop("alive", None)
        _write_text(am_path, json.dumps(am, indent=2, ensure_ascii=False) + "\n")
        out["active_models"] = True
    return out


# ── X-close watchdog (Windows + macOS launchers, D-02) ──────────────────────
# Native model-service ports torn down when the launcher dies; defined once here.
WATCHDOG_PORTS: Tuple[int, ...] = (8000, 8001, 8002, 8003, 8004, 8005)
WATCHDOG_POLL_S = 2.0
SHUTDOWN_DONE = "shutdown.done"
WATCHDOG_PID = "watchdog.pid"


def _wd_log(gr: str, msg: str) -> None:
    try:
        logs = os.path.join(gr, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "watchdog.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " " + msg + "\n")
    except OSError:
        pass


def teardown(
    gr: str,
    ports: Tuple[int, ...] = WATCHDOG_PORTS,
    runner: Callable[..., Any] = subprocess.run,
    killer: Callable[[int], List[int]] = pc.kill_port_listeners,
    listeners_fn: Callable[[int], List[int]] = pc._listener_pids,
    docker_fn: Callable[[str], Optional[str]] = pc.which_tool,
) -> None:
    """Same teardown as the launcher keypress path: compose down in GR, then kill LISTENING owners only.

    Idempotent; never raises (docker missing, compose failure, nothing listening are all fine).
    """
    docker = docker_fn("docker")
    if docker and os.path.isdir(gr):
        try:
            r = runner([docker, "compose", "down"], cwd=gr, timeout=120, capture_output=True, text=True)
            _wd_log(gr, f"teardown: compose down exit {getattr(r, 'returncode', '?')}")
        except Exception as e:  # noqa: BLE001 - teardown must continue
            _wd_log(gr, f"teardown: compose down failed: {e}")
    elif not docker:
        _wd_log(gr, "teardown: docker not found, skipping compose down")
    for port in ports:
        try:
            owners = listeners_fn(port)
            if owners:
                killer(port)
                _wd_log(gr, f"teardown: port {port} listeners {owners} killed")
        except Exception as e:  # noqa: BLE001
            _wd_log(gr, f"teardown: port {port} kill failed: {e}")


def watch_launcher(
    pid: int,
    gr: str,
    created: Optional[int],
    poll: float = WATCHDOG_POLL_S,
    alive_fn: Callable[[int], bool] = pc.pid_alive,
    created_fn: Callable[[int], Optional[int]] = pc.process_create_time,
    teardown_fn: Callable[[str], None] = teardown,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Poll the launcher PID. ``shutdown.done`` (keypress path) -> exit quietly; launcher gone -> teardown.

    A different creation time for the same PID means the PID was reused: treated as dead.
    """
    _wd_log(gr, f"watching launcher pid {pid} (created {created})")
    done = os.path.join(gr, SHUTDOWN_DONE)
    while True:
        if os.path.exists(done):
            _wd_log(gr, "shutdown-done: launcher tore down normally, exiting without teardown")
            return "shutdown-done"
        dead = not alive_fn(pid)
        if not dead and created is not None and created_fn(pid) != created:
            dead = True
        if dead:
            _wd_log(gr, f"launcher pid {pid} gone: running teardown")
            teardown_fn(gr)
            _wd_log(gr, "teardown complete")
            return "teardown"
        sleep_fn(poll)


def launcher_pid(
    pid: int, parent_fn: Callable[[int], Optional[Tuple[int, str]]] = pc.process_parent, max_hops: int = 3
) -> int:
    """Walk up from ``pid`` past venv ``python.exe`` redirectors; return the first non-python process.

    ``parent_fn(pid)`` returns ``(parent_pid, image_name_of_pid)``. `start /b "%PY%" ...` makes the venv
    redirector the parent of the real interpreter, so os.getppid() is not the launcher cmd.exe.
    """
    cur = pid
    for _ in range(max_hops):
        info = parent_fn(cur)
        if not info:
            return cur
        parent, name = info
        if not parent or not name.lower().startswith("python"):
            return cur
        cur = parent
    return cur


def spawn_watchdog(
    gr: str,
    ppid_fn: Callable[[], int] = os.getppid,
    popen: Callable[..., Any] = subprocess.Popen,
    created_fn: Callable[[int], Optional[int]] = pc.process_create_time,
    parent_fn: Callable[[int], Optional[Tuple[int, str]]] = pc.process_parent,
    is_windows: bool = pc.IS_WINDOWS,
    pid: Optional[int] = None,
) -> int:
    """Detach ``watch-launcher`` bound to the launcher (Windows cmd.exe or macOS bash ``$$``, D-02).

    Windows: walks up from the parent past venv redirectors unless ``pid`` is given. POSIX: ``pid``
    (the launcher's ``$$``) is required; without it only a notice is printed.
    """
    if not is_windows and not (pid and pid > 0):
        print("[INFO] spawn-watchdog: --pid <launcher pid> required on this OS; nothing to do.")
        return 0
    for name in (SHUTDOWN_DONE, WATCHDOG_PID):
        try:
            os.remove(os.path.join(gr, name))
        except OSError:
            pass
    target = int(pid) if pid and pid > 0 else launcher_pid(ppid_fn(), parent_fn)
    created = created_fn(target)
    argv = [sys.executable, os.path.abspath(__file__), "watch-launcher", "--pid", str(target),
            "--created", str(created if created is not None else -1), "--gr", gr]
    proc = popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                 close_fds=True, **pc.detached_popen_kwargs())
    _write_text(os.path.join(gr, WATCHDOG_PID), f"{proc.pid}\n")
    _write_text(os.path.join(gr, LAUNCHER_PID), f"{target} {created if created is not None else -1}\n")
    _wd_log(gr, f"spawned watchdog pid {proc.pid} for launcher pid {target}")
    return 0


# ── Single instance + startup cleanup (launchers, phase 21 follow-up) ───────
# A second launcher must never start while the first still runs: the old launcher's teardown (or its
# watchdog's) would kill the NEW services. So the new launcher first asks the old one to shut down,
# waits for it AND its watchdog to exit, and only then clears shutdown.done / stop.flag.
LAUNCHER_PID = "launcher.pid"
STOP_FLAG = "stop.flag"
VISION_CHILD_PORT = 8105  # vision.port + vision.internal_port_offset: the supervisor's llama-server child
STARTUP_PORTS: Tuple[int, ...] = WATCHDOG_PORTS + (VISION_CHILD_PORT,)
STOP_PREVIOUS_TIMEOUT_S = 60.0
WINDOWS_STOP_GRACE_S = 15.0
FORCED_WATCHDOG_WAIT_S = 20.0


def _read_pid_file(path: str) -> Tuple[Optional[int], Optional[int]]:
    """``(pid, created)`` from a pid file (``<pid>`` or ``<pid> <created>``); never raises."""
    try:
        with open(path, encoding="utf-8") as f:
            parts = f.read().split()
        pid = int(parts[0]) if parts else 0
        created = int(parts[1]) if len(parts) > 1 else None
        return (pid if pid > 0 else None), (created if created is not None and created >= 0 else None)
    except (OSError, ValueError):
        return None, None


def _cmdline(pid: int) -> Optional[str]:
    """Command line of ``pid`` (POSIX ``ps``); None when unavailable (always None on Windows)."""
    if pc.IS_WINDOWS:
        return None
    try:
        r = subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        return (r.stdout or "").strip() or None
    except Exception:  # noqa: BLE001
        return None


def _rm(gr: str, *names: str) -> None:
    for n in names:
        try:
            os.remove(os.path.join(gr, n))
        except OSError:
            pass


def _posix_signal(pid: int, sig: int) -> None:
    os.kill(pid, sig)  # POSIX only (never called on Windows: os.kill there is TerminateProcess)


def stop_previous(
    gr: str,
    timeout: float = STOP_PREVIOUS_TIMEOUT_S,
    alive_fn: Callable[[int], bool] = pc.pid_alive,
    created_fn: Callable[[int], Optional[int]] = pc.process_create_time,
    cmdline_fn: Callable[[int], Optional[str]] = _cmdline,
    signal_fn: Callable[[int, int], None] = _posix_signal,
    kill_tree_fn: Callable[[int], None] = pc.kill_process_tree,
    teardown_fn: Callable[[str], None] = teardown,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    say: Callable[[str], None] = print,
    is_windows: bool = pc.IS_WINDOWS,
    self_pid: Optional[int] = None,
) -> str:
    """Ask a still-running previous launcher to shut down; wait (bounded) for it and its watchdog.

    Returns ``"none"`` (nothing running), ``"stopped"`` (it shut itself down) or ``"forced"`` (killed after
    the timeout; the watchdog or this function ran the teardown). Stale pid files are removed. Never raises.
    """
    me = self_pid if self_pid is not None else os.getpid()
    lpid, lcreated = _read_pid_file(os.path.join(gr, LAUNCHER_PID))
    wpid, _ = _read_pid_file(os.path.join(gr, WATCHDOG_PID))

    def launcher_up() -> bool:
        if not lpid or lpid == me or not alive_fn(lpid):
            return False
        if lcreated is not None:
            c = created_fn(lpid)
            if c is not None and c != lcreated:
                return False  # PID reused by an unrelated process
        if not is_windows:
            cmd = cmdline_fn(lpid)
            if not cmd or "start_georhizome" not in cmd:
                return False  # not a GeoRhizome launcher: never signal it
        return True

    def watchdog_up() -> bool:
        if not wpid or wpid == me or not alive_fn(wpid):
            return False
        if not is_windows:
            cmd = cmdline_fn(wpid)
            if not cmd or "watch-launcher" not in cmd:
                return False
        return True

    had_launcher, had_watchdog = launcher_up(), watchdog_up()
    if not had_launcher and not had_watchdog:
        _rm(gr, LAUNCHER_PID, WATCHDOG_PID)
        return "none"
    say("[INFO] 前回の GeoRhizome AI を終了しています... (最大 60 秒お待ちください)")
    _wd_log(gr, f"stop-previous: launcher {lpid if had_launcher else '-'} watchdog {wpid if had_watchdog else '-'}")
    start = clock_fn()
    forced = False
    if had_launcher:
        try:
            if is_windows:
                _write_text(os.path.join(gr, STOP_FLAG), "")  # honoured by GR_STOP_FLAG launchers
            else:
                signal_fn(lpid, signal.SIGTERM)  # launcher cleanup trap: compose down + teardown
        except Exception as e:  # noqa: BLE001
            _wd_log(gr, f"stop-previous: signal failed: {e}")
        limit = min(timeout, WINDOWS_STOP_GRACE_S) if is_windows else timeout
        while launcher_up() and clock_fn() - start < limit:
            sleep_fn(0.5)
        if launcher_up():
            forced = True
            _wd_log(gr, f"stop-previous: launcher {lpid} did not exit, forcing")
            try:
                if is_windows:
                    kill_tree_fn(lpid)
                else:
                    signal_fn(lpid, signal.SIGKILL)
            except Exception as e:  # noqa: BLE001
                _wd_log(gr, f"stop-previous: force kill failed: {e}")
            t1 = clock_fn()
            while launcher_up() and clock_fn() - t1 < 5:
                sleep_fn(0.5)
    # The watchdog must be gone before the new launcher removes shutdown.done (else it tears down the new services).
    wd_deadline = clock_fn() + (FORCED_WATCHDOG_WAIT_S if forced else max(timeout - (clock_fn() - start), 5.0))
    while watchdog_up() and clock_fn() < wd_deadline:
        sleep_fn(0.5)
    if watchdog_up():
        _wd_log(gr, f"stop-previous: watchdog {wpid} still running, killing")
        try:
            if is_windows:
                kill_tree_fn(wpid)
            else:
                signal_fn(wpid, signal.SIGKILL)
        except Exception as e:  # noqa: BLE001
            _wd_log(gr, f"stop-previous: watchdog kill failed: {e}")
        forced = True
        teardown_fn(gr)
    elif forced and not had_watchdog:
        teardown_fn(gr)  # nobody else will clean up after the force-killed launcher
    _rm(gr, LAUNCHER_PID, WATCHDOG_PID)
    return "forced" if forced else "stopped"


def startup_cleanup(
    gr: str,
    stop_fn: Callable[[str], str] = stop_previous,
    teardown_fn: Callable[..., None] = teardown,
    listeners_fn: Callable[[int], List[int]] = pc._listener_pids,
    runner: Callable[..., Any] = subprocess.run,
    which_fn: Callable[[str], Optional[str]] = pc.which_tool,
    say: Callable[[str], None] = print,
    is_windows: bool = pc.IS_WINDOWS,
) -> str:
    """Launcher startup: (1) single instance, (2) clear stale flags, (3) kill stale 8000-8005 + 8105 listeners.

    Order matters: shutdown.done / stop.flag are removed only after the previous launcher and watchdog are gone.
    """
    res = stop_fn(gr)
    _rm(gr, SHUTDOWN_DONE, STOP_FLAG)
    stale = []
    for port in STARTUP_PORTS:
        try:
            if listeners_fn(port):
                stale.append(port)
        except Exception:  # noqa: BLE001
            pass
    if stale:
        say("[INFO] 前回のサービスの残りを停止しています...")
    # compose is left alone here (compose up reconciles it); only listeners are killed.
    teardown_fn(gr, ports=STARTUP_PORTS, docker_fn=lambda _n: None)
    if not is_windows:
        pkill = which_fn("pkill")
        if pkill:
            try:
                runner([pkill, "-f", "llama-server.*--mmproj"], capture_output=True, timeout=10)
            except Exception as e:  # noqa: BLE001
                _wd_log(gr, f"startup-cleanup: pkill failed: {e}")
    return res


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["download", "llm-path", "llm-args", "write-env", "migrate",
                                        "spawn-watchdog", "watch-launcher", "teardown", "startup-cleanup"])
    ap.add_argument("--gr", default=os.path.join(os.path.expanduser("~"), ".georhizome"))
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--created", type=int, default=-1)
    ap.add_argument("--degrade", action="store_true")
    ap.add_argument("--models-dir", default=os.path.join(SOURCE, "models"))
    ap.add_argument("--env", default=os.path.join(SOURCE, "georhizome-ai-source", "server", ".env"))
    a = ap.parse_args(argv)
    if a.command == "startup-cleanup":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        startup_cleanup(a.gr)
        return 0
    if a.command == "spawn-watchdog":
        return spawn_watchdog(a.gr, pid=a.pid or None)
    if a.command == "teardown":
        teardown(a.gr)
        return 0
    if a.command == "watch-launcher":
        watch_launcher(a.pid, a.gr, None if a.created < 0 else a.created)
        return 0
    if a.command == "download":
        return cmd_download(a.models_dir)
    if a.command == "llm-path":
        return cmd_llm_path(a.models_dir)
    if a.command == "llm-args":
        return cmd_llm_args(a.degrade, models_dir=a.models_dir)
    if a.command == "write-env":
        return cmd_write_env(a.env)
    res = migrate(a.env)
    print(f"[INFO] legacy default migration: {res}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
