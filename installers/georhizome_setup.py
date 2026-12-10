#!/usr/bin/env python3
"""GeoRhizome installer/launcher helper (macOS, Linux, Windows). Run with the venv python.

  georhizome_setup.py download   --models-dir DIR   pre-download the default models (embedder, reranker, LLM, pinned sparse)
  georhizome_setup.py llm-path   --models-dir DIR   print the GGUF path the launcher serves on :8003
  georhizome_setup.py write-env  --env PATH          create server/.env if missing (UTF-8, no BOM)
  georhizome_setup.py llm-args [--degrade]           print llama_cpp.server flags for this machine's RAM tier
  georhizome_setup.py migrate    --env PATH          OTA: replace legacy default LLM only if still set
  georhizome_setup.py spawn-watchdog --gr DIR [--pid N]
                                                     Windows + macOS: detach a watchdog bound to the launcher
                                                     (Windows: cmd.exe walk; macOS: --pid $$ required)
  georhizome_setup.py watch-launcher --pid N --created T --gr DIR
                                                     Windows + macOS: tear down when the launcher dies (X-close)
  georhizome_setup.py teardown --gr DIR              compose down in DIR + kill LISTENING owners of 8000-8004

Defaults come from config/app_config.json (`llm`, `embedding`, `reranker`) and
config/model_catalog.json; literal fallbacks live in services/core/model_defaults.py.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.abspath(os.path.join(HERE, ".."))
CONFIG_DIR = os.environ.get("GEORHIZOME_CONFIG_DIR") or os.path.join(SOURCE, "config")
sys.path.insert(0, os.path.join(SOURCE, "services"))

from core import model_defaults as md  # noqa: E402
from core import ram_profile  # noqa: E402
from core import platform_compat as pc  # noqa: E402
from core.platform_compat import IS_APPLE_SILICON  # noqa: E402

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
    return 0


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


_CONTAINER_URL_KEYS = ("GENERIC_OPEN_AI_BASE_PATH", "EMBEDDING_BASE_PATH", "HARDWARE_SERVER_URL", "SPARSE_BASE_PATH")


def sparse_base_path(config_dir: str = CONFIG_DIR) -> str:
    port = (_json(os.path.join(config_dir, "app_config.json")).get("sparse") or {}).get("port") or 8004
    return f"http://host.docker.internal:{int(port)}/v1"


def ensure_sparse_base_path(text: str, config_dir: str = CONFIG_DIR) -> str:
    if re.search(r"^\s*SPARSE_BASE_PATH\s*=", text, re.M):
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + f"SPARSE_BASE_PATH={sparse_base_path(config_dir)}\n"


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
WATCHDOG_PORTS: Tuple[int, ...] = (8000, 8001, 8002, 8003, 8004)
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
    _wd_log(gr, f"spawned watchdog pid {proc.pid} for launcher pid {target}")
    return 0


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["download", "llm-path", "llm-args", "write-env", "migrate",
                                        "spawn-watchdog", "watch-launcher", "teardown"])
    ap.add_argument("--gr", default=os.path.join(os.path.expanduser("~"), ".georhizome"))
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--created", type=int, default=-1)
    ap.add_argument("--degrade", action="store_true")
    ap.add_argument("--models-dir", default=os.path.join(SOURCE, "models"))
    ap.add_argument("--env", default=os.path.join(SOURCE, "georhizome-ai-source", "server", ".env"))
    a = ap.parse_args(argv)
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
