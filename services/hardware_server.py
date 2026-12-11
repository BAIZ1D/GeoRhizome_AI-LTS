#!/usr/bin/env python3
"""
GeoRhizome Hardware & Model Hub FastAPI Server (Port 8002).
Provides dynamic 1-to-1 Odysseus Cookbook integration: hardware detection, HuggingFace
model ranking, quantization selection, 1-click downloads, 1-click onloading, and offloading.
"""

import sys
import os
import json
import re
import time
import subprocess
import yaml
from typing import List, Dict, Any, Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Query
from pydantic import BaseModel
import uvicorn

sys.path.insert(0, os.path.dirname(__file__))
from hwfit.hardware import detect_system
from hwfit.fit import rank_models, analyze_model
from core.platform_compat import IS_WINDOWS, kill_process_tree, pid_alive, kill_port_listeners, detached_popen_kwargs
from core.config_io import CONFIG_LOCK, atomic_write_json, get_config_dir, read_json
from core import model_defaults, ram_profile
import reranker_state
import sparse_state
import vision_state

CONFIG_DIR = get_config_dir()
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVER_ENV_PATH = os.path.join(ROOT_DIR, "georhizome-ai-source", "server", ".env")
ANYTHINGLLM_DB_PATH = os.path.join(ROOT_DIR, "..", "storage", "anythingllm.db")
LEGACY_SENTINEL = "Offloaded"  # display-only in /hardware/status; never written for the reranker
CATALOG_PATH = os.path.join(CONFIG_DIR, "model_catalog.json")
MODELS_CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "models"))
os.makedirs(MODELS_CACHE_DIR, exist_ok=True)

app = FastAPI(title="GeoRhizome Hardware & Model Hub Server", version="1.0.0")

ACTIVE_MODELS_STATE_PATH = os.path.join(CONFIG_DIR, "active_models.json")
BGE_SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "local_bge_server.py"))


def _posix_listening_pids(port: int) -> List[str]:
    """PIDs listening on `port`, excluding this hub (its probe sockets to the port also match lsof)."""
    try:
        out = subprocess.check_output(["lsof", "-ti:%d" % port, "-sTCP:LISTEN"], text=True)
    except Exception:
        return []
    me = str(os.getpid())
    return [p for p in out.split() if p and p != me]

def _has_accel() -> bool:
    import shutil
    from core.platform_compat import IS_APPLE_SILICON
    return bool(IS_APPLE_SILICON or shutil.which("nvidia-smi"))


def _current_profile() -> Dict[str, Any]:
    """RAM-tier profile from config (single resolver shared with the launchers)."""
    cfg = ram_profile.load_app_config(CONFIG_DIR)
    return ram_profile.resolve_profile(ram_profile.detect_ram_gb(), _has_accel(), cfg, CONFIG_DIR)


def _llm_ids(model_path: str, model_id: Optional[str]) -> List[str]:
    return [i for i in (model_id, os.path.basename(model_path)) if i]


def _llm_thinking(model_path: str, model_id: Optional[str] = None) -> bool:
    """Thinking model? From the GGUF's own chat template, name patterns as fallback."""
    cfg = ram_profile.load_app_config(CONFIG_DIR)
    return ram_profile.reasoning_applies(cfg, _llm_ids(model_path, model_id), model_path)


def _llm_launch_args(model_path: Optional[str] = None, model_id: Optional[str] = None) -> List[str]:
    """Launch args for the model about to be served (active_models.json still
    names the previous one at this point, so the model is passed explicitly)."""
    profile = _current_profile()
    if model_path is not None:
        cfg = ram_profile.load_app_config(CONFIG_DIR)
        profile["chat_template"] = ram_profile.resolve_chat_template(
            cfg, CONFIG_DIR, _llm_ids(model_path, model_id), model_path)
        ram_profile.record_llm_runtime(CONFIG_DIR, model_path, _llm_thinking(model_path, model_id))
    return ram_profile.llm_cli_args(profile)


def _llama_cmd(model_path: str, model_id: Optional[str] = None) -> List[str]:
    return [sys.executable, "-m", "llama_cpp.server", "--model", model_path] + _llm_launch_args(model_path, model_id) + [
        "--n_gpu_layers", "-1", "--port", "8003", "--host", "127.0.0.1"]


def _token_limit(profile: Dict[str, Any]) -> int:
    return int(profile["prompt_limit"]) if profile.get("tier") == "low" else int(profile["n_ctx"])


def _write_effective_candidate_count() -> None:
    """Write reranker.effective_candidate_count (tier candidate_count); wide_candidate_count untouched."""
    try:
        reranker_state.write_effective_candidate_count(CONFIG_DIR, _current_profile()["candidate_count"])
    except Exception as e:
        print("[Warning] Failed writing effective_candidate_count:", e)


def load_active_state():
    """Load runtime model state. Seeds config/active_models.json from the tracked
    active_models.default.json when missing, strips persisted liveness flags and
    migrates a legacy reranker "Offloaded" sentinel. Liveness is computed in
    /hardware/status (pid_alive / port probe), never stored."""
    try:
        reranker_state.seed_active_models(CONFIG_DIR)
        reranker_state.migrate_legacy_sentinel(CONFIG_DIR)
        try:
            sparse_state.seed_sparse_entry(CONFIG_DIR)
        except Exception as e:
            print("[Warning] Failed seeding sparse state:", e)
        _write_effective_candidate_count()
        st = read_json(ACTIVE_MODELS_STATE_PATH)
    except Exception as e:
        print("[Warning] Failed loading active models state:", e)
        st = {}
    for info in st.values():
        if isinstance(info, dict):
            info.pop("alive", None)
    if st:
        return st

    app_cfg = read_json(os.path.join(CONFIG_DIR, "app_config.json"))
    gen = (app_cfg.get("llm") or {}).get("model_name")
    emb = (app_cfg.get("embedding") or {}).get("model_name")
    rer = (app_cfg.get("reranker") or {}).get("model_name")
    out: Dict[str, Dict[str, Any]] = {}
    if gen:
        out["generative"] = {"model_id": gen, "name": gen, "port": 8003}
    if emb:
        out["embedding"] = {"model_id": emb, "name": emb, "port": 8000}
    if rer:
        out["reranker"] = {"model_id": rer, "name": rer, "port": 8001}
    return out

def default_generative_model() -> str:
    """Default LLM from app_config.json `llm.model_name` (fallback: model_defaults.FALLBACK_LLM)."""
    return model_defaults.default_llm(read_json(os.path.join(CONFIG_DIR, "app_config.json")))["model_name"]


def find_repo_for_gguf(filename: str) -> Optional[str]:
    """Find the HF repo hosting an uncatalogued GGUF filename (None if not found or offline)."""
    stem = os.path.splitext(os.path.basename(filename))[0]
    try:
        import requests
        r = requests.get(
            "https://huggingface.co/api/models",
            params={"search": re.split(r"[-.](?:q\d|iq\d|f16|bf16|fp16)", stem, flags=re.I)[0], "filter": "gguf", "full": "true", "sort": "downloads", "direction": -1, "limit": 50},
            timeout=10,
        )
        if r.status_code == 200:
            return model_defaults.pick_repo_for_gguf(filename, r.json())
    except Exception as e:
        print(f"[HardwareServer] HF repo lookup for {filename} failed: {e}")
    return None


def resolve_generative_target(model_id: Optional[str], quant: Optional[str]):
    """(repo_id, filename) for a catalogued repo id or GGUF filename, else (None, None)."""
    try:
        catalog = read_json(CATALOG_PATH)
    except Exception:
        catalog = {}
    return model_defaults.resolve_generative(model_id, quant, catalog)


def save_active_state():
    """Persist ACTIVE_PROCESSES (without computed liveness) under CONFIG_LOCK, atomically."""
    try:
        with CONFIG_LOCK:
            data = {
                cat: {
                    k: v for k, v in info.items()
                    if k != "alive" and not (cat == "vision" and k in VISION_EPHEMERAL_KEYS)
                }
                for cat, info in ACTIVE_PROCESSES.items()
                if isinstance(info, dict)
            }
            atomic_write_json(ACTIVE_MODELS_STATE_PATH, data)
    except Exception as e:
        print("[Error] Failed saving active models state:", e)

def _refresh_reranker_state(pid: Optional[int] = None) -> None:
    """Reload the reranker entry written by sync_reranker_state into memory."""
    with CONFIG_LOCK:
        rr = dict((read_json(ACTIVE_MODELS_STATE_PATH).get("reranker") or {}))
        if pid is not None:
            rr["pid"] = pid
            rr["start_time"] = time.time()
        ACTIVE_PROCESSES["reranker"] = rr

def _refresh_sparse_state(pid: Optional[int] = None) -> None:
    """Reload the sparse entry written by sync_sparse_state into memory."""
    with CONFIG_LOCK:
        sp = dict((read_json(ACTIVE_MODELS_STATE_PATH).get("sparse") or {}))
        if pid is not None:
            sp["pid"] = pid
            sp["start_time"] = time.time()
        ACTIVE_PROCESSES["sparse"] = sp

def _sparse_settings_or_400() -> Dict[str, Any]:
    try:
        return sparse_state.get_sparse_settings(CONFIG_DIR)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"sparse config unavailable: {e}")

def _check_sparse_model(requested: Optional[str], settings: Dict[str, Any]) -> str:
    """Only the configured sparse model id is accepted; empty keeps the configured one."""
    configured = settings["model_name"]
    if requested and requested != configured:
        raise HTTPException(status_code=400, detail=f"unsupported sparse model id: {requested}")
    return configured

# The vision supervisor pid lives in memory only: never persisted to active_models.json.
VISION_EPHEMERAL_KEYS = ("pid", "start_time", "alive")
VISION_PROC: Dict[str, Any] = {}


def _vision_cfg() -> Dict[str, Any]:
    try:
        return vision_state.load_vision_config(CONFIG_DIR)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"vision config unavailable: {e}")


def _check_vision_model(requested: Optional[str], cfg: Dict[str, Any]) -> str:
    """Only the configured vision model id is accepted; empty keeps the configured one."""
    configured = cfg["model_name"]
    if requested and requested != configured:
        raise HTTPException(status_code=400, detail=f"unsupported vision model id: {requested}")
    return configured


def _vision_catalog_entry() -> Dict[str, Any]:
    try:
        items = read_json(CATALOG_PATH).get("vision") or []
    except Exception:
        items = []
    return items[0] if items else {}


def _vision_files(cfg: Dict[str, Any]) -> List[Dict[str, str]]:
    """[{name, sha256}] for the LLM and mmproj; sha256 from the catalog entry (empty = unpinned)."""
    entry_files = (_vision_catalog_entry().get("files") or {})
    out = []
    for key, cfg_key in (("llm", "llm_file"), ("mmproj", "mmproj_file")):
        meta = entry_files.get(key) or {}
        out.append({"name": cfg[cfg_key], "sha256": str(meta.get("sha256") or cfg.get(f"{key}_sha256") or "")})
    return out


def _vision_models_dir(cfg: Dict[str, Any]) -> str:
    return os.path.expanduser(str(cfg["models_dir"]))


def _vision_binary_present(cfg: Dict[str, Any]) -> bool:
    name = "llama-server.exe" if IS_WINDOWS else "llama-server"
    if os.path.isfile(os.path.join(os.path.expanduser(str(cfg["binary_dir"])), name)):
        return True
    try:
        from core.platform_compat import which_tool
        return bool(which_tool("llama-server"))
    except Exception:
        return False


def _vision_files_present(cfg: Dict[str, Any]) -> bool:
    d = _vision_models_dir(cfg)
    return all(os.path.isfile(os.path.join(d, f["name"])) for f in _vision_files(cfg))


def _sha256_of(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _refresh_vision_state() -> None:
    """In-memory vision entry from active_models.json (config fallback); never carries a pid."""
    with CONFIG_LOCK:
        entry = dict(read_json(ACTIVE_MODELS_STATE_PATH).get("vision") or {})
    if not entry.get("model_id"):
        cfg = _vision_cfg()
        entry = {"model_id": cfg["model_name"], "name": cfg["model_name"], "port": cfg["port"], "enabled": bool(cfg.get("enabled", True))}
    for k in VISION_EPHEMERAL_KEYS:
        entry.pop(k, None)
    ACTIVE_PROCESSES["vision"] = entry


def _vision_service_health(cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Best-effort supervisor /health ({state: unloaded|loading|loaded|missing_vcredist..., busy}); None if unreachable."""
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{int(cfg['port'])}/health", timeout=1.0) as r:
            data = json.loads(r.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def _vision_download_task(job_id: str, cfg: Dict[str, Any]) -> None:
    """Fetch LLM + mmproj at the pinned revision, verify per-file sha256 (mismatch -> error, file removed)."""
    job = DOWNLOAD_JOBS[job_id]
    try:
        from huggingface_hub import hf_hub_download
        dest = _vision_models_dir(cfg)
        os.makedirs(dest, exist_ok=True)
        files = _vision_files(cfg)
        for i, f in enumerate(files):
            job["message"] = f"Downloading {f['name']} ({i + 1}/{len(files)})..."
            hf_hub_download(repo_id=cfg["model_name"], filename=f["name"], revision=cfg.get("revision") or _vision_catalog_entry().get("revision"), local_dir=dest)
            target = os.path.join(dest, f["name"])
            if f["sha256"]:
                got = _sha256_of(target)
                if got != f["sha256"]:
                    try:
                        os.remove(target)
                    except OSError:
                        pass
                    raise ValueError(f"sha256 mismatch for {f['name']}: expected {f['sha256']}, got {got}")
            job["progress"] = int(100 * (i + 1) / len(files))
        job["status"] = "complete"
        job["progress"] = 100
        job["message"] = "Download complete!"
    except Exception as e:
        print(f"[HardwareServer] Vision download error: {e}")
        job["status"] = "error"
        job["message"] = str(e)

def _active_model_id(cat: str) -> Optional[str]:
    info = ACTIVE_PROCESSES.get(cat) or {}
    if info.get("enabled") is False:
        return None
    return info.get("model_id")

def update_app_config_embedding(model_id: str, dimension: int):
    """Dynamically write embedding model name & derived vector dimension to app_config.json & server/.env."""
    root_dir = ROOT_DIR
    app_config_path = os.path.join(CONFIG_DIR, "app_config.json")
    env_path = SERVER_ENV_PATH

    # 1. Update config/app_config.json
    if os.path.exists(app_config_path):
        try:
            with CONFIG_LOCK:
                with open(app_config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                old_dim = cfg.get("embedding", {}).get("dimension")
                cfg.setdefault("embedding", {})["model_name"] = model_id
                cfg.setdefault("embedding", {})["dimension"] = dimension
                atomic_write_json(app_config_path, cfg)
            print(f"[DynamicConfig] Updated app_config.json -> embedding.model_name={model_id}, dimension={dimension}")

            # If vector dimension changed, purge vector stores automatically to avoid LanceDB mismatch crashes!
            if old_dim is not None and old_dim != dimension and dimension > 0:
                print(f"[DynamicConfig] Vector dimension changed from {old_dim} to {dimension}! Triggering vector store purge...")
                purge_script = os.path.join(root_dir, "scripts", "purge_all_vector_stores.sh")
                if os.path.exists(purge_script):
                    subprocess.run(["bash", purge_script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            print(f"[DynamicConfig Error] Failed updating app_config.json: {e}")

    # 2. Update server/.env
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                content = f.read()
            lines = content.splitlines()
            new_lines = []
            has_pref = False
            has_dim = False
            for line in lines:
                if line.startswith("EMBEDDING_MODEL_PREF="):
                    new_lines.append(f"EMBEDDING_MODEL_PREF='{model_id}'")
                    has_pref = True
                elif line.startswith("EMBEDDING_DIMENSION="):
                    new_lines.append(f"EMBEDDING_DIMENSION={dimension}")
                    has_dim = True
                else:
                    new_lines.append(line)
            if not has_pref:
                new_lines.append(f"EMBEDDING_MODEL_PREF='{model_id}'")
            if not has_dim:
                new_lines.append(f"EMBEDDING_DIMENSION={dimension}")
            with open(env_path, "w", encoding="utf-8") as f:
                f.write("\n".join(new_lines) + "\n")
            print(f"[DynamicConfig] Updated server/.env -> EMBEDDING_MODEL_PREF='{model_id}', EMBEDDING_DIMENSION={dimension}")
        except Exception as e:
            print(f"[DynamicConfig Error] Failed updating server/.env: {e}")


def _embedder_matches_config(model_id: Optional[str]) -> bool:
    """True only when the served embedder model_id AND dimension both equal the configured
    embedding.model_name / embedding.dimension (a merely-present dimension does not skip)."""
    try:
        emb = read_json(os.path.join(CONFIG_DIR, "app_config.json")).get("embedding") or {}
        cfg_model, cfg_dim = emb.get("model_name"), emb.get("dimension")
        served_model, served_dim = model_id, None
        try:
            import requests
            h = requests.get("http://127.0.0.1:8000/health", timeout=2).json()
            served_model = h.get("model") or served_model
            served_dim = h.get("dimension")
        except Exception:
            pass
        if served_dim is None:
            info = read_json(ACTIVE_MODELS_STATE_PATH).get("embedding") or {}
            served_dim = info.get("dimension")
        return bool(cfg_model and cfg_dim and served_model == cfg_model and served_dim == cfg_dim)
    except Exception:
        return False


def probe_and_sync_embedder(model_id: str):
    """Background task to poll Port 8000 until active, derive runtime vector dimension, and sync configs."""
    import time, requests
    time.sleep(2)
    for _ in range(20):
        try:
            res = requests.post("http://127.0.0.1:8000/v1/embeddings", json={"input": "dimension_probe"}, timeout=5)
            if res.status_code == 200:
                vec = res.json()["data"][0]["embedding"]
                dim = len(vec)
                print(f"[DynamicEmbedderProbe] Probed live model '{model_id}' -> derived dimension: {dim}")
                update_app_config_embedding(model_id, dim)
                break
        except Exception:
            time.sleep(1)


def probe_and_sync_llm(model_id: str, default_n_ctx: Optional[int] = None):
    """Background task to poll Port 8003 until active, extract model name and context limit, and sync configs."""
    import time, requests
    if default_n_ctx is None:
        default_n_ctx = _token_limit(_current_profile())
    time.sleep(2)
    for _ in range(20):
        try:
            res = requests.get("http://127.0.0.1:8003/v1/models", timeout=5)
            if res.status_code == 200:
                data = res.json()
                active_models = data.get("data", [])
                served_id = model_id
                if active_models:
                    raw_id = active_models[0].get("id", "")
                    if raw_id:
                        served_id = raw_id.split("/")[-1]
                print(f"[DynamicLLMProbe] Probed live generative LLM '{served_id}' -> context limit: {default_n_ctx}")
                update_app_config_llm(served_id, default_n_ctx)
                break
        except Exception:
            time.sleep(1)


def update_app_config_llm(model_id: str, token_limit: Optional[int] = None):
    """Dynamically write LLM model name & token limit to app_config.json & server/.env."""
    profile = _current_profile()
    if token_limit is None:
        token_limit = _token_limit(profile)
    max_tokens = int(profile["max_tokens"])
    root_dir = ROOT_DIR
    app_config_path = os.path.join(CONFIG_DIR, "app_config.json")
    env_path = SERVER_ENV_PATH

    if os.path.exists(app_config_path):
        try:
            with CONFIG_LOCK:
                with open(app_config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                cfg.setdefault("llm", {})["model_name"] = model_id
                cfg.setdefault("llm", {})["token_limit"] = token_limit
                atomic_write_json(app_config_path, cfg)
            print(f"[DynamicConfig] Updated app_config.json -> llm.model_name={model_id}, token_limit={token_limit}")
        except Exception as e:
            print(f"[DynamicConfig Error] Failed updating app_config.json: {e}")

    if os.path.exists(env_path):
        try:
            with CONFIG_LOCK:
                with open(env_path, "r", encoding="utf-8") as f:
                    content = f.read()
                lines = content.splitlines()
                new_lines = []
                has_pref = False
                has_limit = False
                has_max = False
                for line in lines:
                    if line.startswith("GENERIC_OPEN_AI_MAX_TOKENS=") and max_tokens is not None:
                        new_lines.append(f"GENERIC_OPEN_AI_MAX_TOKENS={max_tokens}")
                        has_max = True
                    elif line.startswith("GENERIC_OPEN_AI_MODEL_PREF="):
                        new_lines.append(f"GENERIC_OPEN_AI_MODEL_PREF='{model_id}'")
                        has_pref = True
                    elif line.startswith("GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT="):
                        new_lines.append(f"GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT={token_limit}")
                        has_limit = True
                    else:
                        new_lines.append(line)
                if not has_pref:
                    new_lines.append(f"GENERIC_OPEN_AI_MODEL_PREF='{model_id}'")
                if not has_limit:
                    new_lines.append(f"GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT={token_limit}")
                if max_tokens is not None and not has_max:
                    new_lines.append(f"GENERIC_OPEN_AI_MAX_TOKENS={max_tokens}")
                with open(env_path, "w", encoding="utf-8") as f:
                    f.write("\n".join(new_lines) + "\n")
                print(f"[DynamicConfig] Updated server/.env -> GENERIC_OPEN_AI_MODEL_PREF='{model_id}', GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT={token_limit}")
        except Exception as e:
            print(f"[DynamicConfig Error] Failed updating server/.env: {e}")

    # 3. Dynamically sync SQLite workspaces database so all generic-openai workspaces track the active model
    db_path = ANYTHINGLLM_DB_PATH
    if os.path.exists(db_path):
        try:
            import sqlite3
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE workspaces SET chatModel = ? WHERE chatProvider = 'generic-openai'",
                (model_id,)
            )
            cursor.execute(
                "UPDATE workspaces SET agentModel = ? WHERE agentProvider = 'generic-openai'",
                (model_id,)
            )
            conn.commit()
            conn.close()
            print(f"[DynamicConfig] Dynamically synchronized SQLite workspaces with active model '{model_id}'")
        except Exception as e:
            print(f"[DynamicConfig Error] Failed syncing SQLite workspaces: {e}")


def update_retrieval_reranker(enabled: bool, model_id: str = "") -> str:
    """The single writer of reranker state: active_models.json, retrieval.yaml and
    app_config.json, under CONFIG_LOCK with atomic writes. Disabling keeps the last
    real model name; the "Offloaded" sentinel is never written."""
    name = reranker_state.sync_reranker_state(CONFIG_DIR, enabled, model_id)
    print(f"[DynamicConfig] Reranker state synced -> enabled={enabled}, model={name}")
    _write_effective_candidate_count()
    return name

ACTIVE_PROCESSES: Dict[str, Dict[str, Any]] = load_active_state()
DOWNLOAD_JOBS: Dict[str, Dict[str, Any]] = {}

class DownloadRequest(BaseModel):
    repo_id: Optional[str] = None
    model_id: Optional[str] = None
    filename: Optional[str] = None
    category: Optional[str] = "generative"
    quant: Optional[str] = "Q4_K_M"

class ServeRequest(BaseModel):
    category: Optional[str] = "generative"
    model_id: Optional[str] = None
    repo_id: Optional[str] = None
    quant: Optional[str] = "Q4_K_M"

class OffloadRequest(BaseModel):
    category: str

@app.get("/hardware/detect")
def hardware_detect():
    """Detect local system hardware specs dynamically."""
    try:
        sys_info = detect_system()
        return {"status": "ok", "system": sys_info}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/hardware/catalog")
def get_catalog(
    category: Optional[str] = None,
    search: Optional[str] = None,
    quant: Optional[str] = None,
    limit: int = 50
):
    """
    Return dynamic Odysseus Cookbook ranking for all HuggingFace & local models.
    Supports filtering by category (generative/chat/reasoning, embedding, reranker),
    quantization (Q2_K, Q3_K_M, Q4_K_M, Q5_K_M, Q8_0, FP16), and search term.
    """
    try:
        sys_info = detect_system()

        # Fetch custom local catalog if present
        local_catalog = {}
        if os.path.exists(CATALOG_PATH):
            try:
                with open(CATALOG_PATH, "r", encoding="utf-8") as f:
                    local_catalog = json.load(f)
            except Exception:
                pass

        annotated_categories = {}

        # Categories mapping
        valid_cats = ["generative", "embedding", "reranker", "sparse", "vision"]
        if category and category.lower() in valid_cats:
            categories_to_process = [category.lower()]
        else:
            categories_to_process = valid_cats

        for cat in categories_to_process:
            if cat == "vision":
                # Vision: only the pinned catalog entry; no ranking or live HF search.
                vcfg = _vision_cfg()
                annotated_categories[cat] = [{
                    "name": item.get("name"),
                    "repo_id": item.get("repo_id"),
                    "revision": item.get("revision"),
                    "provider": "HuggingFace",
                    "use_case": "vision",
                    "quant": item.get("default_quant", "Q8_0"),
                    "size_bytes": item.get("size_bytes"),
                    "fit_badge": "good",
                    "run_mode": "cpu",
                    "description": item.get("description", ""),
                    "license": item.get("license"),
                    "active": _active_model_id("vision") == item.get("repo_id"),
                    "files_present": _vision_files_present(vcfg),
                    "binary_present": _vision_binary_present(vcfg),
                    "gguf_sources": [],
                } for item in local_catalog.get("vision", [])]
                continue
            if cat == "sparse":
                # Sparse: only the configured/catalog model, no ranking or live HF search.
                sp_items = []
                for item in local_catalog.get("sparse", []):
                    sp_items.append({
                        "name": item.get("name"),
                        "repo_id": item.get("repo_id"),
                        "revision": item.get("revision"),
                        "provider": "HuggingFace",
                        "use_case": "sparse",
                        "quant": item.get("default_quant", "Safetensors"),
                        "size_bytes": item.get("size_bytes"),
                        "fit_badge": "good",
                        "run_mode": "cpu",
                        "description": item.get("description", ""),
                        "active": _active_model_id("sparse") == item.get("repo_id"),
                        "gguf_sources": [],
                    })
                annotated_categories[cat] = sp_items
                continue
            use_case_filter = None
            if cat == "generative":
                use_case_filter = None  # Returns top general, chat, coding & reasoning models
            elif cat == "embedding":
                use_case_filter = "embedding"
            elif cat == "reranker":
                use_case_filter = "embedding"

            # Call Odysseus rank_models for hardware fitting
            ranked = rank_models(
                sys_info,
                use_case=use_case_filter,
                limit=limit,
                search=search,
                quant=quant
            )

            # Format items for frontend display
            formatted_items = []
            seen_repos = set()

            for m in ranked:
                repo_id = m.get("name")
                seen_repos.add(repo_id.lower())
                is_active = _active_model_id(cat) == repo_id
                
                formatted_items.append({
                    "name": repo_id.split("/")[-1] if "/" in repo_id else repo_id,
                    "repo_id": repo_id,
                    "provider": m.get("provider", "HuggingFace"),
                    "parameter_count": m.get("parameter_count", "8B"),
                    "use_case": m.get("use_case", "general"),
                    "fit_badge": m.get("fit_level", "good"),
                    "run_mode": m.get("run_mode", "metal"),
                    "quant": m.get("quant", "Q4_K_M"),
                    "est_tps": round(m.get("speed_tps") or 15.0, 1),
                    "required_gb": round(m.get("required_gb") or 4.0, 1),
                    "description": m.get("description", f"{m.get('parameter_count', '8B')} model"),
                    "active": is_active,
                    "gguf_sources": m.get("gguf_sources", [])
                })

            # If user entered a search query, query HuggingFace REST API dynamically like a real-time search engine!
            if search and search.strip():
                try:
                    search_clean = search.strip()
                    hf_search_url = f"https://huggingface.co/api/models?search={urllib.parse.quote(search_clean)}&limit=15"
                    req = urllib.request.Request(hf_search_url, headers={"User-Agent": "GeoRhizome/1.0"})
                    with urllib.request.urlopen(req, timeout=8) as resp:
                        hf_models = json.loads(resp.read().decode("utf-8"))

                    for hfm in hf_models:
                        h_id = hfm.get("id", "")
                        if h_id.lower() not in seen_repos:
                            seen_repos.add(h_id.lower())
                            q_type = "Safetensors/FP16" if cat in ["embedding", "reranker"] or "ruri" in h_id.lower() or "bge" in h_id.lower() else (quant or "Q4_K_M")
                            analysis = analyze_model(
                                {"name": h_id, "parameters_raw": 310_000_000 if cat in ["embedding", "reranker"] else 8_000_000_000, "parameter_count": "310M" if cat in ["embedding", "reranker"] else "8B"},
                                sys_info,
                                target_quant=q_type
                            ) or {}

                            is_act = _active_model_id(cat) == h_id
                            formatted_items.insert(0, {
                                "name": h_id.split("/")[-1] if "/" in h_id else h_id,
                                "repo_id": h_id,
                                "provider": h_id.split("/")[0] if "/" in h_id else "HuggingFace",
                                "parameter_count": "310M" if cat in ["embedding", "reranker"] else "8B",
                                "use_case": cat,
                                "fit_badge": analysis.get("fit_level", "good"),
                                "run_mode": analysis.get("run_mode", "metal"),
                                "quant": q_type.upper(),
                                "est_tps": round(analysis.get("speed_tps") or (45.0 if cat in ["embedding", "reranker"] else 9.8), 1),
                                "required_gb": round(analysis.get("required_gb") or (0.8 if cat in ["embedding", "reranker"] else 4.5), 1),
                                "description": f"Live HuggingFace model ({h_id})",
                                "active": is_act,
                                "gguf_sources": []
                            })
                except Exception as e:
                    print("[Search Engine Error] HuggingFace live search query failed:", e)

            # Append custom local catalog models
            if cat in local_catalog:
                for item in local_catalog[cat]:
                    if item.get("repo_id", "").lower() not in seen_repos:
                        seen_repos.add(item.get("repo_id", "").lower())
                        default_q = quant or item.get("default_quant", "Q4_K_M").upper()
                        params_raw = 8_000_000_000
                        if "3B" in item.get("name", ""):
                            params_raw = 3_000_000_000
                        elif "310M" in item.get("name", ""):
                            params_raw = 310_000_000
                        
                        analysis = analyze_model(
                            {"name": item.get("name"), "parameters_raw": params_raw, "parameter_count": "8B"},
                            sys_info,
                            target_quant=default_q
                        ) or {}

                        is_active = _active_model_id(cat) == item.get("repo_id")
                        
                        formatted_items.insert(0, {
                            "name": item.get("name"),
                            "repo_id": item.get("repo_id"),
                            "provider": "Tokyo Tech / HuggingFace",
                            "parameter_count": "310M" if "310M" in item.get("name", "") else "8B",
                            "use_case": item.get("use_case", "reasoning"),
                            "fit_badge": analysis.get("fit_level", "good"),
                            "run_mode": analysis.get("run_mode", "metal"),
                            "quant": default_q,
                            "est_tps": round(analysis.get("speed_tps") or 12.0, 1),
                            "required_gb": round(analysis.get("required_gb") or 4.5, 1),
                            "description": item.get("description", ""),
                            "active": is_active,
                            "gguf_sources": item.get("files", {})
                        })

            annotated_categories[cat] = formatted_items

        return {"status": "ok", "system": sys_info, "catalog": annotated_categories}

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/hardware/hf-files")
def hf_files(repo_id: str = Query(...)):
    """Fetch GGUF files for a given HuggingFace repository or general search query."""
    try:
        import urllib.request, urllib.parse
        sys_info = detect_system()
        gguf_files = []

        clean_query = repo_id.strip()
        if "/" in clean_query:
            # Direct repository inspection
            url = f"https://huggingface.co/api/models/{urllib.parse.quote(clean_query, safe='/')}"
            req = urllib.request.Request(url, headers={"User-Agent": "GeoRhizome/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            siblings = data.get("siblings", [])
            model_files = [s.get("rfilename", "") for s in siblings if any(s.get("rfilename", "").endswith(ext) for ext in [".gguf", ".safetensors", ".bin", ".onnx", "config.json"])]
            
            if model_files:
                for r_filename in model_files:
                    if r_filename.endswith(".gguf") or r_filename.endswith(".safetensors") or r_filename.endswith(".bin") or r_filename.endswith(".onnx") or r_filename == "config.json":
                        quant = "Q4_K_M" if ".gguf" in r_filename else "Safetensors/FP16"
                        analysis = analyze_model(
                            {"name": r_filename, "parameters_raw": 310_000_000, "parameter_count": "310M"},
                            sys_info,
                            target_quant=quant
                        ) or {}
                        gguf_files.append({
                            "filename": r_filename,
                            "repo_id": clean_query,
                            "size_mb": 620.0 if "310m" in clean_query.lower() else 4500.0,
                            "quant": quant.upper(),
                            "est_tps": round(analysis.get("speed_tps") or 45.0, 1),
                            "required_gb": round(analysis.get("required_gb") or 0.8, 1),
                            "fit_badge": analysis.get("fit_level", "good")
                        })
            else:
                analysis = analyze_model(
                    {"name": clean_query, "parameters_raw": 310_000_000, "parameter_count": "310M"},
                    sys_info,
                    target_quant="Safetensors"
                ) or {}
                gguf_files.append({
                    "filename": f"{clean_query.split('/')[-1]}.safetensors",
                    "repo_id": clean_query,
                    "size_mb": 620.0,
                    "quant": "SAFETENSORS",
                    "est_tps": round(analysis.get("speed_tps") or 45.0, 1),
                    "required_gb": round(analysis.get("required_gb") or 0.8, 1),
                    "fit_badge": analysis.get("fit_level", "good")
                })
        else:
            # Search across all Hugging Face repositories for matching models
            search_url = f"https://huggingface.co/api/models?search={urllib.parse.quote(clean_query)}&limit=15"
            req = urllib.request.Request(search_url, headers={"User-Agent": "GeoRhizome/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                models_found = json.loads(resp.read().decode("utf-8"))

            for m in models_found:
                m_id = m.get("id", "")
                analysis = analyze_model(
                    {"name": m_id, "parameters_raw": 8_000_000_000, "parameter_count": "8B"},
                    sys_info,
                    target_quant="Q4_K_M"
                ) or {}
                gguf_files.append({
                    "filename": f"{m_id.split('/')[-1]}.Q4_K_M.gguf",
                    "repo_id": m_id,
                    "size_mb": 4500.0,
                    "quant": "Q4_K_M",
                    "est_tps": round(analysis.get("speed_tps") or 9.8, 1),
                    "required_gb": round(analysis.get("required_gb") or 5.4, 1),
                    "fit_badge": analysis.get("fit_level", "good")
                })

        return {"status": "ok", "repo_id": clean_query, "files": gguf_files}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "repo_id": repo_id, "files": [], "error": str(e)}

@app.post("/hardware/download")
def download_model(req: DownloadRequest, bg_tasks: BackgroundTasks):
    """Initiate 1-click model download."""
    sparse_cfg = None
    vision_cfg = None
    if (req.category or "").lower() == "vision":
        vision_cfg = _vision_cfg()
        _check_vision_model(req.repo_id or req.model_id, vision_cfg)
        req.repo_id = vision_cfg["model_name"]
    elif (req.category or "").lower() == "sparse":
        sparse_cfg = _sparse_settings_or_400()
        _check_sparse_model(req.repo_id or req.model_id, sparse_cfg)
        req.repo_id = sparse_cfg["model_name"]
    job_id = f"dl-{req.repo_id.replace('/', '_')}"
    if job_id in DOWNLOAD_JOBS and DOWNLOAD_JOBS[job_id]["status"] == "downloading":
        return {"status": "downloading", "job_id": job_id, "message": "Download already in progress"}

    DOWNLOAD_JOBS[job_id] = {
        "repo_id": req.repo_id,
        "filename": req.filename,
        "status": "downloading",
        "progress": 0,
        "message": "Starting HuggingFace download..."
    }

    def _async_sparse_download():
        try:
            from huggingface_hub import snapshot_download
            print(f"[HardwareServer] Downloading sparse model {sparse_cfg['model_name']}...")
            snapshot_download(repo_id=sparse_cfg["model_name"], revision=sparse_cfg["revision"])
            DOWNLOAD_JOBS[job_id]["status"] = "complete"
            DOWNLOAD_JOBS[job_id]["progress"] = 100
            DOWNLOAD_JOBS[job_id]["message"] = "Download complete!"
        except Exception as e:
            print(f"[HardwareServer] Sparse download error: {e}")
            DOWNLOAD_JOBS[job_id]["status"] = "error"
            DOWNLOAD_JOBS[job_id]["message"] = str(e)

    def _async_download():
        cat_repo, cat_file = resolve_generative_target(req.repo_id, req.quant)
        target_fn = req.filename or cat_file or f"{req.repo_id.split('/')[-1]}.Q4_K_M.gguf"
        ACTIVE_DOWNLOAD_STATE["is_downloading"] = True
        ACTIVE_DOWNLOAD_STATE["filename"] = target_fn
        ACTIVE_DOWNLOAD_STATE["target_model"] = req.repo_id
        ACTIVE_DOWNLOAD_STATE["start_time"] = time.time()
        try:
            from huggingface_hub import hf_hub_download
            print(f"[HardwareServer] Downloading GGUF {target_fn} from HF {req.repo_id}...")
            hf_hub_download(repo_id=req.repo_id, filename=target_fn, local_dir=MODELS_CACHE_DIR)
            DOWNLOAD_JOBS[job_id]["status"] = "complete"
            DOWNLOAD_JOBS[job_id]["progress"] = 100
            DOWNLOAD_JOBS[job_id]["message"] = "Download complete!"
        except Exception as e:
            print(f"[HardwareServer] Download error: {e}")
            DOWNLOAD_JOBS[job_id]["status"] = "error"
            DOWNLOAD_JOBS[job_id]["message"] = str(e)
        finally:
            ACTIVE_DOWNLOAD_STATE["is_downloading"] = False

    if vision_cfg:
        bg_tasks.add_task(_vision_download_task, job_id, vision_cfg)
        return {"status": "started", "job_id": job_id}
    bg_tasks.add_task(_async_sparse_download if sparse_cfg else _async_download)
    return {"status": "started", "job_id": job_id}

ACTIVE_DOWNLOAD_STATE = {"is_downloading": False, "filename": "", "target_model": "", "start_time": 0}

@app.post("/hardware/serve")
def serve_model(req: ServeRequest, background_tasks: BackgroundTasks):
    """1-Click Onload model into local server."""
    cat = req.category.lower()

    if cat == "vision":
        cfg = _vision_cfg()
        _check_vision_model(req.model_id or req.repo_id, cfg)
        port = int(cfg["port"])
        try:
            kill_port_listeners(port)
        except Exception as e:
            print(f"[HardwareServer] vision port teardown failed: {e}")
        # Starts the lazy supervisor only; the VLM itself loads on the first picture.
        # `enabled` stays whatever the user configured (global default for the workspace toggle).
        model_id = vision_state.sync_vision_state(CONFIG_DIR, bool(cfg.get("enabled", True)), cfg["model_name"])
        vision_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "local_vision_server.py"))
        try:
            p = subprocess.Popen([sys.executable, vision_script], **detached_popen_kwargs())
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"failed to start vision server: {e}")
        VISION_PROC.update({"pid": p.pid, "start_time": time.time()})
        _refresh_vision_state()
        save_active_state()
        return {
            "status": "ok",
            "message": f"Successfully started vision supervisor ({model_id}) on port {port}; the model loads lazily.",
            "pid": p.pid,
            "binary_present": _vision_binary_present(cfg),
            "files_present": _vision_files_present(cfg),
        }

    if cat == "sparse":
        cfg = _sparse_settings_or_400()
        _check_sparse_model(req.model_id or req.repo_id, cfg)
        port = int(cfg["port"])
        try:
            kill_port_listeners(port)
        except Exception as e:
            print(f"[HardwareServer] sparse port teardown failed: {e}")
        # State is written before the child starts so it reads the enabled model.
        model_id = sparse_state.sync_sparse_state(CONFIG_DIR, True, cfg["model_name"])
        sparse_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "local_sparse_server.py"))
        try:
            p = subprocess.Popen([sys.executable, sparse_script], **detached_popen_kwargs())
        except Exception as e:
            sparse_state.sync_sparse_state(CONFIG_DIR, False, model_id)
            _refresh_sparse_state()
            save_active_state()
            raise HTTPException(status_code=500, detail=f"failed to start sparse server: {e}")
        _refresh_sparse_state(pid=p.pid)
        save_active_state()
        return {"status": "ok", "message": f"Successfully loaded sparse {model_id} on port {port}", "pid": p.pid}

    if cat == "reranker":
        try:
            import platform
            if platform.system() == "Windows":
                out = subprocess.check_output(f"netstat -ano | findstr :8001", shell=True, text=True)
                for line in out.splitlines():
                    if f":8001" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True)
            else:
                pids = "\n".join(_posix_listening_pids(8001))
                if pids:
                    for p in pids.splitlines():
                        subprocess.run(f"kill -9 {p}", shell=True)
        except Exception:
            pass

        # Empty model_id keeps the current configured reranker (resolved by the sync).
        model_id = req.model_id or req.repo_id or ""
        # State is written before the child starts so it reads the new model.
        model_id = update_retrieval_reranker(True, model_id)

        reranker_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "local_reranker_server.py"))
        env = os.environ.copy()
        env["RERANKER_MODEL_PREF"] = model_id
        p = subprocess.Popen([sys.executable, reranker_script], env=env)
        _refresh_reranker_state(pid=p.pid)
        save_active_state()
        return {"status": "ok", "message": f"Successfully loaded reranker {model_id} on port 8001", "pid": p.pid}

    elif cat == "embedding":
        try:
            import platform
            if platform.system() == "Windows":
                out = subprocess.check_output(f"netstat -ano | findstr :8000", shell=True, text=True)
                for line in out.splitlines():
                    if f":8000" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True)
            else:
                pids = "\n".join(_posix_listening_pids(8000))
                if pids:
                    for p in pids.splitlines():
                        subprocess.run(f"kill -9 {p}", shell=True)
        except Exception:
            pass

        env = os.environ.copy()
        if req.model_id:
            env["EMBEDDING_MODEL_PREF"] = req.model_id
        p = subprocess.Popen([sys.executable, BGE_SCRIPT], env=env)
        ACTIVE_PROCESSES["embedding"] = {"pid": p.pid, "model_id": req.model_id, "name": req.model_id, "port": 8000, "start_time": time.time()}
        
        # Probe only when the served embedder does not already match the configured model AND dimension
        if not _embedder_matches_config(req.model_id):
            background_tasks.add_task(probe_and_sync_embedder, req.model_id)
        save_active_state()
        return {"status": "ok", "message": f"Successfully loaded embedder {req.model_id} on port 8000", "pid": p.pid}

    elif cat == "generative":
        default_model = default_generative_model()
        actual_model_id = req.model_id or req.repo_id or default_model
        if not (req.model_id or req.repo_id):
            req.model_id = actual_model_id
            req.quant = None  # use the catalog default quant for the default model
        update_app_config_llm(actual_model_id)
        _write_effective_candidate_count()
        # Kill any old listener on port 8003
        try:
            import platform
            if platform.system() == "Windows":
                out = subprocess.check_output(f"netstat -ano | findstr :8003", shell=True, text=True)
                for line in out.splitlines():
                    if f":8003" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True)
            else:
                pids = "\n".join(_posix_listening_pids(8003))
                if pids:
                    for p in pids.splitlines():
                        subprocess.run(f"kill -9 {p}", shell=True)
        except Exception:
            pass

        # Look up model filename in catalog (repo id or filename) before guessing
        catalog_repo, target_file = resolve_generative_target(actual_model_id, req.quant)
        if catalog_repo:
            download_repo = catalog_repo
        else:
            # Uncatalogued: keep a given GGUF filename verbatim, never derive "<id>.Q4_K_M.gguf"
            download_repo, target_file = model_defaults.split_gguf_id(actual_model_id)
            if target_file and not download_repo:
                download_repo = find_repo_for_gguf(target_file)

        if not target_file and download_repo:
            try:
                import requests
                r = requests.get(f"https://huggingface.co/api/models/{actual_model_id}", timeout=5)
                if r.status_code == 200:
                    siblings = r.json().get("siblings", [])
                    ggufs = [f["rfilename"] for f in siblings if f.get("rfilename", "").endswith(".gguf")]
                    if ggufs:
                        q_target = (req.quant or "Q4_K_M").lower().replace("-", "_")
                        matched = [f for f in ggufs if q_target in f.lower()]
                        target_file = matched[0] if matched else ggufs[0]
            except Exception as e:
                print(f"[HardwareServer] HF API resolution error: {e}")

        models_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "models"))
        os.makedirs(models_dir, exist_ok=True)

        is_mlx = "mlx" in actual_model_id.lower() or (req.quant and "mlx" in req.quant.lower())

        def run_gguf_serve_task():
            nonlocal target_file
            if is_mlx:
                # MLX Model Serving Flow (mlx_lm server)
                model_folder_name = actual_model_id.split("/")[-1]
                mlx_model_path = os.path.join(models_dir, model_folder_name)
                ACTIVE_DOWNLOAD_STATE["is_downloading"] = True
                ACTIVE_DOWNLOAD_STATE["filename"] = model_folder_name
                ACTIVE_DOWNLOAD_STATE["target_model"] = actual_model_id
                ACTIVE_DOWNLOAD_STATE["start_time"] = time.time()
                try:
                    from huggingface_hub import snapshot_download
                    print(f"[HardwareServer] Downloading MLX model weights for {actual_model_id} into {mlx_model_path}...")
                    snapshot_download(repo_id=actual_model_id, local_dir=mlx_model_path)
                except Exception as e:
                    print(f"[HardwareServer] MLX download error: {e}")
                    ACTIVE_DOWNLOAD_STATE["error"] = str(e)
                finally:
                    ACTIVE_DOWNLOAD_STATE["is_downloading"] = False

                cmd = [
                    sys.executable, "-m", "mlx_lm", "server",
                    "--model", mlx_model_path,
                    "--port", "8003",
                    "--host", "127.0.0.1"
                ]
                p = subprocess.Popen(cmd)
                ACTIVE_PROCESSES["generative"] = {
                    "pid": p.pid,
                    "model_id": actual_model_id,
                    "name": actual_model_id,
                    "quant": req.quant or "MLX-4bit",
                    "port": 8003,
                    "start_time": time.time(),
                }
                save_active_state()
                return

            # 1. Check if model already exists locally in models/ directory
            local_direct_path = os.path.join(models_dir, actual_model_id)
            has_valid_weights = False
            if os.path.exists(local_direct_path):
                if os.path.isfile(local_direct_path):
                    has_valid_weights = True
                elif os.path.isdir(local_direct_path):
                    # Check for .safetensors files inside directory
                    for root, _, files in os.walk(local_direct_path):
                        if any(f.endswith(".safetensors") for f in files):
                            has_valid_weights = True
                            break

            if has_valid_weights:
                print(f"[HardwareServer] Serving existing local model file directly from {local_direct_path}...")
                is_mlx_local = os.path.isdir(local_direct_path) or "mlx" in actual_model_id.lower() or actual_model_id.endswith(".safetensors")
                if is_mlx_local:
                    cmd = [sys.executable, "-m", "mlx_lm", "server", "--model", local_direct_path, "--port", "8003", "--host", "127.0.0.1"]
                else:
                    cmd = _llama_cmd(local_direct_path, actual_model_id)
                
                p = subprocess.Popen(cmd)
                ACTIVE_PROCESSES["generative"] = {
                    "pid": p.pid,
                    "model_id": req.model_id,
                    "name": req.model_id,
                    "quant": req.quant or ("MLX" if is_mlx_local else "GGUF"),
                    "port": 8003,
                    "start_time": time.time(),
                }
                background_tasks.add_task(probe_and_sync_llm, req.model_id)
                save_active_state()
                return

            # GGUF Model Download & Serving Flow (llama_cpp.server)
            if not target_file and download_repo:
                try:
                    import requests
                    r = requests.get(f"https://huggingface.co/api/models/{download_repo}", timeout=10)
                    if r.status_code == 200:
                        siblings = r.json().get("siblings", [])
                        ggufs = [f["rfilename"] for f in siblings if f.get("rfilename", "").endswith(".gguf")]
                        if ggufs:
                            q_target = (req.quant or "Q4_K_M").lower().replace("-", "_")
                            matched = [f for f in ggufs if q_target in f.lower()]
                            target_file = matched[0] if matched else ggufs[0]
                except Exception as e:
                    print(f"[HardwareServer] HF API resolution error: {e}")

            if not target_file:
                target_file = f"{download_repo.split('/')[-1]}.Q4_K_M.gguf"

            model_path = os.path.join(models_dir, target_file)
            if not os.path.exists(model_path) and not download_repo:
                msg = f"No Hugging Face repo found for {target_file}; use 'owner/repo/{target_file}' or add it to model_catalog.json"
                print(f"[HardwareServer] {msg}")
                ACTIVE_DOWNLOAD_STATE["error"] = msg
                return
            if os.path.exists(model_path):
                print(f"[HardwareServer] Model file {target_file} already exists on disk. Serving directly...")
                cmd = _llama_cmd(model_path, actual_model_id)
                p = subprocess.Popen(cmd)
                ACTIVE_PROCESSES["generative"] = {
                    "pid": p.pid,
                    "model_id": req.model_id,
                    "name": req.model_id,
                    "quant": req.quant or "GGUF",
                    "port": 8003,
                    "start_time": time.time(),
                }
                background_tasks.add_task(probe_and_sync_llm, req.model_id)
                save_active_state()
                return

            ACTIVE_DOWNLOAD_STATE["is_downloading"] = True
            ACTIVE_DOWNLOAD_STATE["filename"] = target_file
            ACTIVE_DOWNLOAD_STATE["target_model"] = req.model_id
            ACTIVE_DOWNLOAD_STATE["start_time"] = time.time()
            try:
                from huggingface_hub import hf_hub_download
                print(f"[HardwareServer] Downloading single GGUF file {target_file} for {req.model_id}...")
                hf_hub_download(
                    repo_id=download_repo,
                    filename=target_file,
                    local_dir=models_dir
                )
            except Exception as e:
                print(f"[HardwareServer] GGUF download error: {e}")
                ACTIVE_DOWNLOAD_STATE["error"] = str(e)
            finally:
                ACTIVE_DOWNLOAD_STATE["is_downloading"] = False

            if os.path.exists(model_path):
                cmd = _llama_cmd(model_path, actual_model_id)
                p = subprocess.Popen(cmd)
                ACTIVE_PROCESSES["generative"] = {
                    "pid": p.pid,
                    "model_id": req.model_id,
                    "name": req.model_id,
                    "quant": req.quant,
                    "port": 8003,
                    "start_time": time.time(),
                }
                background_tasks.add_task(probe_and_sync_llm, req.model_id)
                save_active_state()
            else:
                print(f"[HardwareServer] Error: Model file {model_path} could not be downloaded.")

        background_tasks.add_task(run_gguf_serve_task)
        return {"status": "ok", "message": f"Successfully initiated onboarding for {req.model_id} on Port 8003"}

    raise HTTPException(status_code=400, detail=f"Unknown category: {cat}")

@app.post("/hardware/offload")
def offload_model(req: OffloadRequest):
    """1-Click Offload model to free VRAM/RAM immediately."""
    cat = req.category.lower()

    if cat == "vision":
        cfg = _vision_cfg()
        try:
            kill_port_listeners(int(cfg["port"]))
        except Exception as e:
            print(f"[HardwareServer] vision port teardown failed: {e}")
        VISION_PROC.clear()
        # The supervisor owns the internal llama-server child; stop it too (offset port).
        try:
            kill_port_listeners(int(cfg["port"]) + int(cfg["internal_port_offset"]))
        except Exception as e:
            print(f"[HardwareServer] vision internal port teardown failed: {e}")
        vision_state.sync_vision_state(CONFIG_DIR, bool(cfg.get("enabled", True)), "")
        _refresh_vision_state()
        save_active_state()
        return {"status": "ok", "message": f"Successfully offloaded vision supervisor from port {cfg['port']} and reclaimed RAM."}

    if cat == "sparse":
        cfg = _sparse_settings_or_400()
        try:
            kill_port_listeners(int(cfg["port"]))
        except Exception as e:
            print(f"[HardwareServer] sparse port teardown failed: {e}")
        sparse_state.sync_sparse_state(CONFIG_DIR, False, "")
        _refresh_sparse_state()
        save_active_state()
        return {"status": "ok", "message": f"Successfully offloaded sparse encoder from port {cfg['port']} and reclaimed RAM."}

    if cat == "embedding":
        # Kill processes listening on port 8000 (Fast-BGE Embedder)
        try:
            import platform
            if platform.system() == "Windows":
                out = subprocess.check_output(f"netstat -ano | findstr :8000", shell=True, text=True)
                for line in out.splitlines():
                    if f":8000" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True)
            else:
                pids = "\n".join(_posix_listening_pids(8000))
                if pids:
                    for p in pids.splitlines():
                        subprocess.run(f"kill -9 {p}", shell=True)
        except Exception:
            pass
        ACTIVE_PROCESSES["embedding"] = {
            "model_id": "Offloaded",
            "name": "No Embedder Loaded (Offloaded)",
            "port": 8000,
            "alive": False
        }
        save_active_state()
        update_app_config_embedding("Offloaded", 0)
        return {"status": "ok", "message": "Successfully offloaded BGE embedder from Port 8000 and reclaimed RAM/VRAM."}

    elif cat == "reranker":
        # Kill processes listening on port 8001 (Reranker)
        try:
            import platform
            if platform.system() == "Windows":
                out = subprocess.check_output(f"netstat -ano | findstr :8001", shell=True, text=True)
                for line in out.splitlines():
                    if f":8001" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True)
            else:
                pids = "\n".join(_posix_listening_pids(8001))
                if pids:
                    for p in pids.splitlines():
                        subprocess.run(f"kill -9 {p}", shell=True)
        except Exception:
            pass
        update_retrieval_reranker(False)
        _refresh_reranker_state()
        save_active_state()
        return {"status": "ok", "message": "Successfully offloaded Reranker from Port 8001 and reclaimed RAM/VRAM."}

    elif cat == "generative":
        # Kill process listening on port 8003 (Chat LLM Server)
        try:
            import platform
            if platform.system() == "Windows":
                out = subprocess.check_output(f"netstat -ano | findstr :8003", shell=True, text=True)
                for line in out.splitlines():
                    if f":8003" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True)
            else:
                pids = "\n".join(_posix_listening_pids(8003))
                if pids:
                    for p in pids.splitlines():
                        subprocess.run(f"kill -9 {p}", shell=True)
        except Exception:
            pass
        ACTIVE_PROCESSES["generative"] = {
            "model_id": "Offloaded",
            "name": "No Generative LLM Loaded (Offloaded)",
            "port": 8003,
            "alive": False
        }
        save_active_state()
        update_app_config_llm("Offloaded", 0)
        return {"status": "ok", "message": "Successfully offloaded Generative LLM from Port 8003 and reclaimed RAM/VRAM."}

@app.post("/hardware/cancel_download")
def cancel_download():
    """Cancel all active GGUF download requests and purge .cache directory."""
    ACTIVE_DOWNLOAD_STATE["is_downloading"] = False
    ACTIVE_DOWNLOAD_STATE["filename"] = ""
    ACTIVE_DOWNLOAD_STATE["target_model"] = ""
    cache_dir = os.path.join(MODELS_CACHE_DIR, ".cache")
    if os.path.exists(cache_dir):
        try:
            shutil.rmtree(cache_dir)
        except Exception:
            pass
    return {"status": "ok", "message": "All download requests cancelled and temporary download cache purged."}

@app.post("/hardware/purge_cache")
def purge_model_cache():
    """Purge all downloaded GGUF files and caches sitting in models/ directory."""
    ACTIVE_DOWNLOAD_STATE["is_downloading"] = False
    ACTIVE_DOWNLOAD_STATE["filename"] = ""
    ACTIVE_DOWNLOAD_STATE["target_model"] = ""
    models_dir = MODELS_CACHE_DIR
    deleted_count = 0
    if os.path.exists(models_dir):
        for item in os.listdir(models_dir):
            fp = os.path.join(models_dir, item)
            try:
                if os.path.isfile(fp) or os.path.islink(fp):
                    os.unlink(fp)
                    deleted_count += 1
                elif os.path.isdir(fp):
                    shutil.rmtree(fp)
                    deleted_count += 1
            except Exception:
                pass
    return {"status": "ok", "message": f"Successfully purged model cache and deleted {deleted_count} items."}

@app.post("/hardware/download")
def download_model_endpoint(req: ServeRequest, background_tasks: BackgroundTasks):
    """Download and onboard model endpoint alias."""
    return serve_model(req, background_tasks)

DOWNLOAD_JOBS: Dict[str, Any] = {}

def get_formatted_size(bytes_size: int) -> str:
    if bytes_size >= 1024 ** 3:
        return f"{bytes_size / (1024 ** 3):.2f} GB"
    elif bytes_size >= 1024 ** 2:
        return f"{bytes_size / (1024 ** 2):.1f} MB"
    elif bytes_size >= 1024:
        return f"{bytes_size / 1024:.0f} KB"
    return f"{bytes_size} B"

@app.get("/hardware/downloaded")
def list_downloaded_files():
    """List all downloaded model binary files sitting in models/ directory."""
    files_list = []
    models_dir = MODELS_CACHE_DIR
    if os.path.exists(models_dir):
        for root, dirs, files in os.walk(models_dir):
            if ".cache" in root:
                continue
            for f in files:
                if f.endswith(".gguf") or f.endswith(".safetensors") or f.endswith(".bin"):
                    fp = os.path.join(root, f)
                    if os.path.isfile(fp):
                        sz = os.path.getsize(fp)
                        if sz > 1024 * 1024:  # Only count real model binaries > 1MB
                            files_list.append({
                                "filename": f,
                                "filepath": fp,
                                "size_bytes": sz,
                                "size_formatted": get_formatted_size(sz)
                            })
    return {"status": "ok", "files": files_list}

@app.delete("/hardware/downloaded/{filename:path}")
def delete_downloaded_file(filename: str):
    """Permanently delete a downloaded GGUF/model file from models/ directory."""
    fp = os.path.join(MODELS_CACHE_DIR, filename)
    if os.path.exists(fp) and os.path.isfile(fp):
        try:
            os.remove(fp)
            return {"status": "ok", "message": f"Successfully deleted {filename} from disk."}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to delete file: {e}")
    raise HTTPException(status_code=404, detail=f"File {filename} not found.")

def is_port_active(port: Optional[int]) -> bool:
    if not port:
        return False
    try:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            return s.connect_ex(('127.0.0.1', port)) == 0
    except Exception:
        return False

@app.get("/hardware/status")
def hardware_status():
    """Get active processes and background download jobs."""
    active_summary = {}
    if "vision" not in ACTIVE_PROCESSES:
        try:
            _refresh_vision_state()
        except Exception:
            pass
    for cat, info in ACTIVE_PROCESSES.items():
        mid = info.get("model_id") or LEGACY_SENTINEL
        enabled = info.get("enabled") is not False
        pid = VISION_PROC.get("pid") if cat == "vision" else info.get("pid")
        port = info.get("port")
        is_alive = bool(
            mid != LEGACY_SENTINEL
            and enabled
            and ((pid_alive(pid) if pid else False) or is_port_active(port))
        )
        entry = {
            "model_id": mid,
            "name": info.get("name", mid),
            "quant": info.get("quant", "FP16"),
            "port": port,
            "alive": is_alive,
        }
        if cat == "sparse":
            entry["enabled"] = enabled
        if cat == "vision":
            try:
                vcfg = _vision_cfg()
                health = (_vision_service_health(vcfg) if is_alive else None) or {}
                entry.update({
                    "enabled": enabled,
                    "binary_present": _vision_binary_present(vcfg),
                    "files_present": _vision_files_present(vcfg),
                    "state": health.get("state"),
                    "busy": bool(health.get("busy")),
                })
            except Exception:
                entry["enabled"] = enabled
        if cat == "reranker":
            entry["enabled"] = enabled
            if not enabled:
                # Display-only sentinel for the UI; files keep the real model name.
                entry["last_model_id"] = mid
                entry["model_id"] = LEGACY_SENTINEL
                entry["name"] = "No Reranker Loaded (Offloaded)"
        active_summary[cat] = entry

    # Scan models/.cache for active download metrics if ACTIVE_DOWNLOAD_STATE is active
    downloads_info = {"is_downloading": False, "files": []}
    if ACTIVE_DOWNLOAD_STATE.get("is_downloading"):
        start_t = ACTIVE_DOWNLOAD_STATE.get("start_time", 0)
        total_dl = 0
        cache_download_dir = os.path.join(MODELS_CACHE_DIR, ".cache", "huggingface", "download")
        if os.path.exists(cache_download_dir):
            for f in os.listdir(cache_download_dir):
                if f.endswith(".incomplete"):
                    fp = os.path.join(cache_download_dir, f)
                    if os.path.isfile(fp):
                        try:
                            # Count if modified after start_time or within last 10 minutes
                            mtime = os.path.getmtime(fp)
                            if mtime >= start_t - 5:
                                total_dl += os.path.getsize(fp)
                        except Exception:
                            pass

        fn = ACTIVE_DOWNLOAD_STATE.get("filename") or "GGUF model"
        formatted_sz = get_formatted_size(total_dl) if total_dl > 0 else "Connecting..."
        status_msg = f"Downloading {fn} from HuggingFace ({formatted_sz})..." if total_dl > 0 else f"Connecting to HuggingFace to download {fn}..."

        downloads_info = {
            "is_downloading": True,
            "filename": fn,
            "target_model": ACTIVE_DOWNLOAD_STATE.get("target_model"),
            "downloaded_bytes": total_dl,
            "downloaded_formatted": formatted_sz,
            "status_text": status_msg
        }

    return {
        "status": "ok",
        "active_processes": active_summary,
        "downloads": downloads_info
    }

if __name__ == "__main__":
    port = int(os.getenv("HARDWARE_SERVER_PORT", "8002"))
    print(f"🚀 Launching GeoRhizome Hardware & Model Hub Server on http://127.0.0.1:{port} ...")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
