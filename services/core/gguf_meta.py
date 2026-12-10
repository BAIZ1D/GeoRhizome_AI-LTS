"""Read the chat template embedded in a GGUF header (stdlib only, no gguf/llama deps).

Used to decide whether a chat model is a thinking model: thinking models
(Qwen3, DeepSeek-R1 distills, ...) reference ``<think>`` in their own chat
template; Qwen2.5 / Llama / Swallow do not.
"""

from __future__ import annotations

import os
import re
import struct
from typing import BinaryIO, Optional

GGUF_MAGIC = b"GGUF"
CHAT_TEMPLATE_KEY = "tokenizer.chat_template"
THINK_MARKERS = ("<think>", "enable_thinking")

# GGUF value types: fixed byte sizes; 8 = string, 9 = array.
_FIXED = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_STRING, _ARRAY = 8, 9
_MAX_KV = 100_000


def _u32(f: BinaryIO) -> int:
    return struct.unpack("<I", f.read(4))[0]


def _u64(f: BinaryIO) -> int:
    return struct.unpack("<Q", f.read(8))[0]


def _skip(f: BinaryIO, vtype: int) -> None:
    if vtype == _STRING:
        f.seek(_u64(f), os.SEEK_CUR)
    elif vtype == _ARRAY:
        atype, n = _u32(f), _u64(f)
        if atype == _STRING:
            for _ in range(n):
                f.seek(_u64(f), os.SEEK_CUR)
        elif atype in _FIXED:
            f.seek(_FIXED[atype] * n, os.SEEK_CUR)
        else:
            raise ValueError(f"unsupported GGUF array type {atype}")
    elif vtype in _FIXED:
        f.seek(_FIXED[vtype], os.SEEK_CUR)
    else:
        raise ValueError(f"unsupported GGUF value type {vtype}")


def first_shard(path: str) -> str:
    """Split GGUFs keep metadata in shard 00001."""
    return re.sub(r"-\d{5}-of-(\d{5})\.gguf$", r"-00001-of-\1.gguf", path)


def read_chat_template(path: str) -> Optional[str]:
    """tokenizer.chat_template of a GGUF (first shard), or None if absent/unreadable."""
    try:
        with open(first_shard(path), "rb") as f:
            if f.read(4) != GGUF_MAGIC:
                return None
            if _u32(f) < 2:  # v1 used 32-bit lengths; not produced by current tools
                return None
            _u64(f)  # tensor count
            n_kv = _u64(f)
            for _ in range(min(n_kv, _MAX_KV)):
                key = f.read(_u64(f)).decode("utf-8", "replace")
                vtype = _u32(f)
                if key == CHAT_TEMPLATE_KEY and vtype == _STRING:
                    return f.read(_u64(f)).decode("utf-8", "replace")
                _skip(f, vtype)
    except (OSError, ValueError, struct.error):
        return None
    return None


def supports_thinking(path: str) -> Optional[bool]:
    """True/False from the GGUF's own chat template; None when it cannot be read."""
    tpl = read_chat_template(path)
    if tpl is None:
        return None
    return any(m in tpl for m in THINK_MARKERS)
