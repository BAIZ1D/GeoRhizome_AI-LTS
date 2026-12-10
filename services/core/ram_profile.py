"""Single RAM-tier resolver for LLM launch args and reranker candidate caps.

Stdlib + the existing config loader only (no torch). Every launcher and server
consumes ``resolve_profile`` so the n_ctx / KV / candidate values cannot drift.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config_io import atomic_write_json, get_config_dir, read_json, read_yaml  # noqa: E402
from core.gguf_meta import supports_thinking  # noqa: E402
from core.platform_compat import IS_APPLE_SILICON, IS_WINDOWS  # noqa: E402

log = logging.getLogger("ram_profile")

# Documented last-resort fallbacks (config files are the source of truth).
FALLBACK_LOW_RAM_MAX_GB = 9.0
FALLBACK_HIGH_MIN_RAM_GB = 15.0
FALLBACK_N_CTX = 16384
FALLBACK_MAX_TOKENS = 4096
FALLBACK_PROMPT_LIMIT = 12000
FALLBACK_CANDIDATES = {"low": 15, "medium": 30, "high": 30}

KV_TYPES = {"f16": "1", "q8_0": "8"}  # llama_cpp.server expects GGML type ids
N_CTX_MIN, N_CTX_MAX = 1024, 131072
# llama-cpp-python 0.3.19 chat formats that read a tokenizer_config.json (llm.chat_template).
CHAT_FORMATS_WITH_CONFIG = {"hf-tokenizer-config"}


# Fallback only, when the GGUF's own chat template cannot be read: model ids
# containing one of these (case-insensitive) count as thinking models;
# override with llm.reasoning.models in app_config.json.
FALLBACK_THINKING_MODELS = ("qwen3",)


LLM_RUNTIME_FILE = "llm_runtime.json"


def record_llm_runtime(config_dir: Optional[str], model_path: str, thinking: bool) -> None:
    """Write which GGUF :8003 is serving and whether it thinks (read by the Node
    server per request). Own file: active_models.json is rewritten from the
    hub's memory, which would drop a field the launcher added."""
    path = os.path.join(config_dir or get_config_dir(), LLM_RUNTIME_FILE)
    try:
        atomic_write_json(path, {"model_file": os.path.basename(model_path), "thinking": bool(thinking)})
    except OSError as e:
        log.warning("could not write %s: %s", path, e)


def _active_generative(config_dir: Optional[str]) -> Dict[str, Any]:
    am = read_json(os.path.join(config_dir or get_config_dir(), "active_models.json")) or {}
    gen = am.get("generative")
    return gen if isinstance(gen, dict) else {}


def active_generative_ids(config_dir: Optional[str] = None) -> List[str]:
    """model_id/name of the generative entry in active_models.json ([] if none)."""
    gen = _active_generative(config_dir)
    return [str(v) for v in (gen.get("model_id"), gen.get("name")) if v]


def reasoning_applies(
    cfg: Optional[Dict[str, Any]],
    model_ids: Optional[List[str]],
    model_path: Optional[str] = None,
) -> bool:
    """True when the served LLM is a thinking model.

    First choice: the GGUF's own chat template (``model_path``) mentions
    <think>. Fallback when it cannot be read: llm.reasoning.models patterns
    against the ids. The shipped default GGUF is named only by its shard file,
    so an id whose basename equals llm.filename also counts as llm.repo_id.
    No ids -> the configured default (llm.model_name, llm.repo_id).
    """
    if model_path:
        detected = supports_thinking(model_path)
        if detected is not None:
            return detected
    llm = (cfg or {}).get("llm") or {}
    pats = (llm.get("reasoning") or {}).get("models")
    if not isinstance(pats, list) or not pats:
        pats = list(FALLBACK_THINKING_MODELS)
    ids = [str(i) for i in (model_ids or []) if i]
    if not ids:
        ids = [str(v) for v in (llm.get("model_name"), llm.get("repo_id")) if v]
    if not ids:
        return True  # nothing configured: keep the Qwen3 default
    default_file = os.path.basename(str(llm.get("filename") or ""))
    if default_file and any(os.path.basename(i) == default_file for i in ids) and llm.get("repo_id"):
        ids.append(str(llm["repo_id"]))
    low = [i.lower() for i in ids]
    return any(str(p).lower() in i for p in pats if p for i in low)


def resolve_chat_template(
    cfg: Optional[Dict[str, Any]],
    config_dir: Optional[str] = None,
    model_ids: Optional[List[str]] = None,
    model_path: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """llm.chat_template -> {"chat_format", "path"} (absolute) or None.

    Qwen3 thinking cannot be enabled through llama-cpp-python 0.3.19's GGUF
    template (no enable_thinking kwarg), so the launchers pass a tokenizer_config
    whose generation prompt opens the assistant turn with "<think>\n". Missing
    or invalid config -> None (server falls back to the GGUF template, logged).
    Only thinking models (``reasoning_applies``) get it: Qwen2.5 and others
    echo a stray </think> under the Qwen3 template. ``model_ids`` defaults to
    the active_models.json generative entry.
    """
    ct = ((cfg or {}).get("llm") or {}).get("chat_template")
    if not isinstance(ct, dict) or ct.get("enabled") is False:
        return None
    if model_ids is None and model_path is None:
        recorded = read_json(os.path.join(config_dir or get_config_dir(), LLM_RUNTIME_FILE)).get("thinking")
        if isinstance(recorded, bool):
            if not recorded:
                log.info("llm.chat_template skipped: served model recorded thinking=false")
                return None
        elif not reasoning_applies(cfg, active_generative_ids(config_dir)):
            log.info("llm.chat_template skipped: active model is not a thinking model")
            return None
    elif not reasoning_applies(cfg, model_ids or [], model_path):
        ids = model_ids or [model_path]
        log.info("llm.chat_template skipped: %s is not a thinking model; using the GGUF template", ids)
        return None
    fmt = ct.get("chat_format")
    rel = ct.get("hf_tokenizer_config")
    if fmt not in CHAT_FORMATS_WITH_CONFIG or not isinstance(rel, str) or not rel.strip():
        log.warning("llm.chat_template ignored (chat_format=%r, hf_tokenizer_config=%r)", fmt, rel)
        return None
    path = rel if os.path.isabs(rel) else os.path.join(config_dir or get_config_dir(), rel)
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        log.warning("llm.chat_template file missing: %s; using the GGUF template", path)
        return None
    return {"chat_format": fmt, "path": path}


def low_ram_max_gb(cfg: Optional[Dict[str, Any]]) -> float:
    try:
        return float(((cfg or {}).get("llm") or {}).get("low_ram_max_gb") or FALLBACK_LOW_RAM_MAX_GB)
    except (TypeError, ValueError):
        return FALLBACK_LOW_RAM_MAX_GB


def detect_ram_gb() -> float:
    """Total physical RAM in GiB (0.0 if undetectable)."""
    try:
        if IS_WINDOWS:
            import ctypes

            class _MEM(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            m = _MEM()
            m.dwLength = ctypes.sizeof(_MEM)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):  # type: ignore[attr-defined]
                return m.ullTotalPhys / (1024 ** 3)
            return 0.0
        if sys.platform == "darwin" or IS_APPLE_SILICON:
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5)
            return int(out.stdout.strip()) / (1024 ** 3)
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / (1024 ** 2)
    except Exception as e:  # noqa: BLE001
        log.warning("RAM detection failed: %s", e)
    return 0.0


def _load_tiers(config_dir: Optional[str]) -> Dict[str, Dict[str, Any]]:
    try:
        doc = read_yaml(os.path.join(config_dir or get_config_dir(), "reranker_tiers.yaml"))
        return dict(doc.get("tiers") or {})
    except Exception as e:  # noqa: BLE001
        log.warning("reranker_tiers.yaml unavailable (%s); using documented fallbacks", e)
        return {}


def load_app_config(config_dir: Optional[str] = None) -> Dict[str, Any]:
    return read_json(os.path.join(config_dir or get_config_dir(), "app_config.json"))


def resolve_profile(
    ram_gb: float, has_accel: bool, cfg: Optional[Dict[str, Any]], config_dir: Optional[str] = None
) -> Dict[str, Any]:
    """Resolve the RAM tier and its LLM/reranker parameters from config."""
    cfg = cfg or {}
    llm = cfg.get("llm") or {}
    tiers = _load_tiers(config_dir)
    high_min = float((tiers.get("high") or {}).get("min_ram_gb", FALLBACK_HIGH_MIN_RAM_GB))

    if ram_gb < low_ram_max_gb(cfg):
        tier = "low"
    elif ram_gb >= high_min and has_accel:
        tier = "high"
    else:
        tier = "medium"

    # Explicit tier candidate_count wins; wide_candidate_count is never an input here.
    cc = (tiers.get(tier) or {}).get("candidate_count")
    candidate_count = int(cc) if cc else FALLBACK_CANDIDATES[tier]

    if tier == "low":
        lp = llm.get("low_ram_profile") or {}
        n_ctx = lp.get("n_ctx", 8192)
        kv = lp.get("kv_cache_type", "q8_0")
        flash = lp.get("flash_attn", True)
        max_tokens = lp.get("max_tokens", 2048)
        prompt_limit = lp.get("prompt_limit", 5600)
    else:
        n_ctx = llm.get("n_ctx", FALLBACK_N_CTX)
        kv = llm.get("kv_cache_type")
        flash = llm.get("flash_attn", False)
        max_tokens = llm.get("max_tokens", FALLBACK_MAX_TOKENS)
        prompt_limit = llm.get("prompt_limit", FALLBACK_PROMPT_LIMIT)

    return {
        "tier": tier,
        "reranker_tier": tier,
        "ram_gb": float(ram_gb),
        "n_ctx": int(n_ctx),
        "kv_cache_type": kv,
        "flash_attn": bool(flash),
        "max_tokens": int(max_tokens),
        "prompt_limit": int(prompt_limit),
        "candidate_count": candidate_count,
        "chat_template": resolve_chat_template(cfg, config_dir),
    }


def llm_cli_args(profile: Dict[str, Any], degrade: bool = False) -> List[str]:
    """argv fragment for llama_cpp.server. Validated; never shell-interpolated."""
    n_ctx = profile.get("n_ctx")
    if isinstance(n_ctx, bool) or not isinstance(n_ctx, int) or not (N_CTX_MIN <= n_ctx <= N_CTX_MAX):
        raise ValueError(f"n_ctx out of range {N_CTX_MIN}..{N_CTX_MAX}: {n_ctx!r}")
    kv = profile.get("kv_cache_type")
    if kv is not None and kv not in KV_TYPES:
        raise ValueError(f"kv_cache_type {kv!r} not in {sorted(KV_TYPES)}")
    # llama_cpp.server defaults logits_all=True: an n_ctx x n_vocab float32 array
    # (8192 x 151936 = 4.6 GB, 16384 = 9.3 GB). Nothing here uses logprobs.
    args: List[str] = ["--n_ctx", str(n_ctx), "--logits_all", "False"]
    ct = profile.get("chat_template")
    if isinstance(ct, dict) and ct.get("chat_format") in CHAT_FORMATS_WITH_CONFIG and ct.get("path"):
        args += ["--chat_format", ct["chat_format"], "--hf_tokenizer_config_path", ct["path"]]
    if degrade:
        return args
    flash = bool(profile.get("flash_attn"))
    if kv is not None:
        args += ["--type_k", KV_TYPES[kv]]
        if flash:
            args += ["--type_v", KV_TYPES[kv]]
    if flash:
        args += ["--flash_attn", "True"]
    return args


def cli_join(args: List[str]) -> str:
    """Join argv for a launcher's unquoted %LLM_ARGS% / $LLM_ARGS expansion.

    cmd.exe honours double quotes, so Windows paths with spaces are quoted.
    POSIX shells word-split $LLM_ARGS without quote removal: a path with
    whitespace cannot survive, so it is logged (install under a space-free home).
    """
    out: List[str] = []
    for a in args:
        if any(ch.isspace() for ch in a):
            if IS_WINDOWS:
                a = f'"{a}"'
            else:
                log.warning("llm arg contains whitespace and will be split by the shell: %s", a)
        out.append(a)
    return " ".join(out)


def _main(argv: List[str]) -> int:
    cfg = load_app_config()
    ram = detect_ram_gb()
    accel = IS_APPLE_SILICON
    profile = resolve_profile(ram, accel, cfg)
    if "--args" in argv:
        print(cli_join(llm_cli_args(profile, degrade="--degrade" in argv)))
    else:
        print(json.dumps(profile))
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
