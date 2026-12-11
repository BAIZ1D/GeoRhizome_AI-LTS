"""Single locked, atomic writer of vision (VLM) state, plus the config loader.

Files kept consistent:
  - active_models.json   vision.{model_id, name, port, enabled}  (never pid/alive/start_time)
  - app_config.json      vision.{enabled, model_name}

``load_vision_config`` is the only reader other vision code uses. Every key has a
documented fallback in ``DEFAULTS`` (mirrors the shipped ``vision`` block in
config/app_config.json; the file value always wins, nested dicts merge per key).
``vision.enabled`` defaults to True (D2). Scope is pictures only (D18).
"""

from __future__ import annotations

import copy
import os
from typing import Any, Dict, Optional

from core.config_io import CONFIG_LOCK, atomic_write_json, read_json

ACTIVE = "active_models.json"
APP = "app_config.json"

DEFAULTS: Dict[str, Any] = {
    "enabled": True,
    "model_name": "Qwen/Qwen3-VL-2B-Instruct-GGUF",
    "llm_file": "Qwen3VL-2B-Instruct-Q8_0.gguf",
    "mmproj_file": "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf",
    "port": 8005,
    "internal_port_offset": 100,
    "base_url": "http://host.docker.internal:8005",
    "binary_dir": "~/.georhizome/source/bin/llama.cpp",
    "models_dir": "~/.georhizome/storage/models",
    "ctx": 4096,
    "threads": 4,
    "parallel": 1,
    "cache_ram": 0,
    "health_timeout_s": 300,
    "image_min_tokens": 1024,
    "image_max_tokens": 2048,
    "max_pixels": 50000000,
    "timeout_ms": 110000,
    "cold_timeout_ms": 300000,
    "overall_timeout_ms": 900000,
    "idle_unload_seconds": 60,
    "sampling": {"temperature": 0, "repeat_penalty": 1.05, "top_k": 20, "top_p": 0.8, "cache_prompt": False},
    "retry_sampling": {"temperature": 0.3, "repeat_penalty": 1.15},
    "max_tokens": {"text": 512, "photo": 160},
    "prompts": {"ja": {"text": "", "photo": ""}},
    "loop_guard": [
        {"min_repeat_len": 2, "max_repeat_len": 8, "min_repeats": 5},
        {"min_repeat_len": 9, "max_repeat_len": 80, "min_repeats": 3},
    ],
    "busy_marker_path": "~/.georhizome/storage/vision.busy",
    "busy_marker_stale_seconds": 60,
    "peers_unload": [8000, 8001, 8003],
    "peer_kill_ports": [8003],  # peers without /unload (llama_cpp.server): stopped, never re-served (R1)
    "prompt_lang": "ja",
    "flowchart_edge_source": "geometry",
}


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_vision_config(config_dir: str) -> Dict[str, Any]:
    """app_config.json ``vision`` block merged over DEFAULTS (missing block -> defaults)."""
    block = read_json(os.path.join(config_dir, APP)).get("vision")
    return _merge(DEFAULTS, block if isinstance(block, dict) else {})


def sync_vision_state(config_dir: str, enabled: bool, model_id: Optional[str] = "") -> str:
    """Write vision enabled/model to active_models.json and app_config.json atomically
    under CONFIG_LOCK. Returns the model name written.

    ``model_id`` must equal the configured vision.model_name (ValueError otherwise);
    empty means "keep the configured name". Liveness keys are never written."""
    with CONFIG_LOCK:
        cp = os.path.join(config_dir, APP)
        app = read_json(cp)
        block = app.get("vision")
        if not isinstance(block, dict):
            block = {}
        configured = block.get("model_name") or DEFAULTS["model_name"]
        if model_id and model_id != configured:
            raise ValueError(f"unsupported vision model id: {model_id!r}")
        port = block.get("port", DEFAULTS["port"])

        ap = os.path.join(config_dir, ACTIVE)
        active = read_json(ap)
        entry = dict(active.get("vision") or {})
        entry.update({"model_id": configured, "name": configured, "port": port, "enabled": bool(enabled)})
        for k in ("pid", "alive", "start_time"):
            entry.pop(k, None)
        active["vision"] = entry

        block["enabled"] = bool(enabled)
        block["model_name"] = configured
        app["vision"] = block

        atomic_write_json(ap, active)
        atomic_write_json(cp, app)
        return configured
