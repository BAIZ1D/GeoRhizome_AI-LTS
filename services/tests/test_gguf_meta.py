from __future__ import annotations

import struct

from core import gguf_meta, ram_profile as rp


def _s(b: bytes) -> bytes:
    return struct.pack("<Q", len(b)) + b


def write_gguf(path, template=None):
    """Minimal GGUF v3 header: a few KVs (incl. a string array) before the template."""
    kvs = [
        _s(b"general.architecture") + struct.pack("<I", 8) + _s(b"qwen2"),
        _s(b"qwen2.context_length") + struct.pack("<I", 4) + struct.pack("<I", 32768),
        _s(b"tokenizer.ggml.tokens") + struct.pack("<I", 9) + struct.pack("<IQ", 8, 2) + _s(b"a") + _s(b"<think>"),
        _s(b"tokenizer.ggml.scores") + struct.pack("<I", 9) + struct.pack("<IQ", 6, 2) + struct.pack("<ff", 0, 0),
    ]
    if template is not None:
        kvs.append(_s(b"tokenizer.chat_template") + struct.pack("<I", 8) + _s(template.encode()))
    with open(path, "wb") as f:
        f.write(b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, len(kvs)) + b"".join(kvs))


def test_reads_template_and_detects_thinking(tmp_path):
    q3 = tmp_path / "q3.gguf"
    write_gguf(q3, "{% if enable_thinking %}<think>{% endif %}")
    q25 = tmp_path / "q25.gguf"
    write_gguf(q25, "<|im_start|>assistant\n")
    assert gguf_meta.supports_thinking(str(q3)) is True
    assert gguf_meta.supports_thinking(str(q25)) is False  # "<think>" in the vocab alone does not count


def test_unreadable_is_none(tmp_path):
    none = tmp_path / "none.gguf"
    write_gguf(none)
    junk = tmp_path / "junk.gguf"
    junk.write_bytes(b"not a gguf")
    assert gguf_meta.supports_thinking(str(none)) is None
    assert gguf_meta.supports_thinking(str(junk)) is None
    assert gguf_meta.supports_thinking(str(tmp_path / "missing.gguf")) is None


def test_split_gguf_reads_first_shard(tmp_path):
    write_gguf(tmp_path / "m-00001-of-00002.gguf", "<think>")
    write_gguf(tmp_path / "m-00002-of-00002.gguf")
    assert gguf_meta.supports_thinking(str(tmp_path / "m-00002-of-00002.gguf")) is True


def test_gguf_template_beats_name_patterns(tmp_path):
    cfg = {"llm": {"chat_template": {}, "reasoning": {}}}
    named_qwen3_no_think = tmp_path / "Qwen3-Instruct-2507.gguf"
    write_gguf(named_qwen3_no_think, "<|im_start|>assistant\n")
    assert rp.reasoning_applies(cfg, ["Qwen/Qwen3-4B-Instruct-2507"], str(named_qwen3_no_think)) is False
    r1 = tmp_path / "DeepSeek-R1-Distill.gguf"
    write_gguf(r1, "<think>\n")
    assert rp.reasoning_applies(cfg, ["deepseek-ai/DeepSeek-R1-Distill"], str(r1)) is True
    # unreadable file -> name pattern fallback
    assert rp.reasoning_applies(cfg, ["Qwen/Qwen3-8B"], str(tmp_path / "missing.gguf")) is True


def test_record_llm_runtime(tmp_path):
    rp.record_llm_runtime(str(tmp_path), "/x/models/Qwen2.5.gguf", False)
    import json
    assert json.loads((tmp_path / "llm_runtime.json").read_text()) == {"model_file": "Qwen2.5.gguf", "thinking": False}
