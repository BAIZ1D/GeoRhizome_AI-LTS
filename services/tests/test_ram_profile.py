from __future__ import annotations

import copy
import json
import os

import pytest

from conftest import REPO_CONFIG
from core import ram_profile as rp
import reranker_runtime as rr


@pytest.fixture
def cfg():
    with open(os.path.join(REPO_CONFIG, "app_config.json"), encoding="utf-8") as f:
        return json.load(f)


def test_low_8_0(cfg):
    p = rp.resolve_profile(8.0, False, cfg, REPO_CONFIG)
    assert p["tier"] == p["reranker_tier"] == "low"
    assert (p["n_ctx"], p["kv_cache_type"], p["flash_attn"], p["max_tokens"], p["prompt_limit"], p["candidate_count"]) == (
        8192, "q8_0", True, 2048, 5600, 15)


def test_low_8_6_tolerance(cfg):
    assert rp.resolve_profile(8.6, False, cfg, REPO_CONFIG)["tier"] == "low"


def test_medium_9_0(cfg):
    p = rp.resolve_profile(9.0, False, cfg, REPO_CONFIG)
    assert p["tier"] == "medium" and p["n_ctx"] == 16384 and p["kv_cache_type"] is None
    assert p["flash_attn"] is False and p["candidate_count"] == 30


def test_high_16_accel(cfg):
    p = rp.resolve_profile(16.0, True, cfg, REPO_CONFIG)
    assert p["tier"] == "high" and p["candidate_count"] == 30


def test_wide_candidate_fixed_point(cfg):
    c = copy.deepcopy(cfg)
    c["reranker"]["wide_candidate_count"] = 15
    assert rp.resolve_profile(16.0, True, c, REPO_CONFIG)["candidate_count"] == 30


def test_cli_args_q8(cfg):
    p = rp.resolve_profile(8.0, False, cfg, REPO_CONFIG)
    assert rp.llm_cli_args(p) == ["--n_ctx", "8192", "--logits_all", "False"] + ["--chat_format", "hf-tokenizer-config", "--hf_tokenizer_config_path", os.path.join(REPO_CONFIG, "chat_templates", "qwen3_thinking.tokenizer_config.json")] + [
        "--type_k", "8", "--type_v", "8", "--flash_attn", "True"]


def test_cli_args_default(cfg):
    p = rp.resolve_profile(16.0, False, cfg, REPO_CONFIG)
    assert rp.llm_cli_args(p) == ["--n_ctx", "16384", "--logits_all", "False"] + ["--chat_format", "hf-tokenizer-config", "--hf_tokenizer_config_path", os.path.join(REPO_CONFIG, "chat_templates", "qwen3_thinking.tokenizer_config.json")]


def test_type_v_never_without_flash():
    args = rp.llm_cli_args({"n_ctx": 8192, "kv_cache_type": "q8_0", "flash_attn": False})
    assert "--type_v" not in args and "--flash_attn" not in args


def test_degrade_keeps_n_ctx(cfg):
    p = rp.resolve_profile(8.0, False, cfg, REPO_CONFIG)
    assert rp.llm_cli_args(p, degrade=True) == ["--n_ctx", "8192", "--logits_all", "False"] + ["--chat_format", "hf-tokenizer-config", "--hf_tokenizer_config_path", os.path.join(REPO_CONFIG, "chat_templates", "qwen3_thinking.tokenizer_config.json")]


def test_chat_template_missing_or_disabled(cfg, tmp_path):
    c = copy.deepcopy(cfg)
    c["llm"]["chat_template"]["hf_tokenizer_config"] = "nope.json"
    assert rp.resolve_chat_template(c, str(tmp_path)) is None
    c["llm"]["chat_template"] = {"enabled": False, "chat_format": "hf-tokenizer-config", "hf_tokenizer_config": "x"}
    assert rp.resolve_chat_template(c, REPO_CONFIG) is None
    c["llm"]["chat_template"] = {"chat_format": "chatml", "hf_tokenizer_config": "chat_templates/qwen3_thinking.tokenizer_config.json"}
    assert rp.resolve_chat_template(c, REPO_CONFIG) is None
    del c["llm"]["chat_template"]
    p = rp.resolve_profile(16.0, False, c, REPO_CONFIG)
    assert rp.llm_cli_args(p) == ["--n_ctx", "16384", "--logits_all", "False"]


def test_thinking_template_only_for_thinking_models(cfg):
    """Qwen2.5 under the Qwen3 template echoed a stray </think> (mac UAT 12-10)."""
    tpl = rp.resolve_chat_template(cfg, REPO_CONFIG, ["Q8_0-00001-of-00002.gguf"])
    assert tpl and tpl["path"].endswith("qwen3_thinking.tokenizer_config.json")
    assert rp.resolve_chat_template(cfg, REPO_CONFIG, ["webbigdata/Qwen3-0.6B_WBD"])
    for ids in (["dahara1/Qwen2.5-1.5B-Instruct-gguf-japanese-imatrix-128K", "Qwen2.5-1.5B-Instruct-Q3_K_M.gguf"],
                ["tokyotech-llm/Llama-3.1-Swallow-8B-Instruct-v0.5"]):
        assert rp.resolve_chat_template(cfg, REPO_CONFIG, ids) is None
        assert not rp.reasoning_applies(cfg, ids)
    c = copy.deepcopy(cfg)
    c["llm"]["reasoning"]["models"] = ["swallow"]
    assert rp.reasoning_applies(c, ["tokyotech-llm/Llama-3.1-Swallow-8B-Instruct-v0.5"])
    assert rp.reasoning_applies({"llm": {}}, [])  # nothing configured keeps the default


def test_chat_template_follows_active_models(cfg, tmp_path):
    import shutil
    shutil.copytree(os.path.join(REPO_CONFIG, "chat_templates"), tmp_path / "chat_templates")
    (tmp_path / "active_models.json").write_text(json.dumps(
        {"generative": {"model_id": "dahara1/Qwen2.5-1.5B-Instruct-gguf-japanese-imatrix-128K"}}))
    assert rp.resolve_chat_template(cfg, str(tmp_path)) is None
    (tmp_path / "active_models.json").write_text(json.dumps(
        {"generative": {"model_id": "Q8_0-00001-of-00002.gguf"}}))
    assert rp.resolve_chat_template(cfg, str(tmp_path)) is not None
    # The served GGUF's recorded flag (llm_runtime.json) wins over the name.
    rp.record_llm_runtime(str(tmp_path), "Q8_0-00001-of-00002.gguf", False)
    assert rp.resolve_chat_template(cfg, str(tmp_path)) is None


def test_thinking_template_opens_think():
    """Rendered with the same jinja2 settings llama-cpp-python 0.3.19 uses (hf-tokenizer-config)."""
    jinja2 = pytest.importorskip("jinja2")
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    with open(os.path.join(REPO_CONFIG, "chat_templates", "qwen3_thinking.tokenizer_config.json"), encoding="utf-8") as f:
        tc = json.load(f)
    assert tc["eos_token"] == "<|im_end|>" and tc["bos_token"]
    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(tc["chat_template"])
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "<think>x</think>\n\na1"},
        {"role": "user", "content": [{"type": "text", "text": "q2"}, {"type": "image_url", "image_url": {"url": "u"}}]},
        {"role": "assistant", "content": ""},  # appended by hf_tokenizer_config_to_chat_formatter
    ]
    out = env.render(messages=msgs, bos_token=tc["bos_token"], eos_token=tc["eos_token"])
    assert out == (
        "<|im_start|>system\nsys<|im_end|>\n<|im_start|>user\nq1<|im_end|>\n"
        "<|im_start|>assistant\na1<|im_end|>\n<|im_start|>user\nq2<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n"
    )


def test_cli_join_quotes_on_windows(monkeypatch):
    monkeypatch.setattr(rp, "IS_WINDOWS", True)
    assert rp.cli_join(["--a", "C:\\Users\\A B\\t.json"]) == '--a "C:\\Users\\A B\\t.json"'
    monkeypatch.setattr(rp, "IS_WINDOWS", False)
    assert rp.cli_join(["--a", "/x/y"]) == "--a /x/y"


@pytest.mark.parametrize("kv,n", [("q4_0", 8192), ("q8_0; rm", 8192), (None, 512), (None, 999999), (None, "8192")])
def test_validation(kv, n):
    with pytest.raises(ValueError):
        rp.llm_cli_args({"n_ctx": n, "kv_cache_type": kv, "flash_attn": True})


def test_medium_min_ram_injected_from_single_key(cfg):
    doc = rr.load_tiers_doc(REPO_CONFIG)
    assert doc["tiers"]["medium"]["min_ram_gb"] == rp.low_ram_max_gb(cfg) == 9.0
    with open(os.path.join(REPO_CONFIG, "reranker_tiers.yaml"), encoding="utf-8") as f:
        text = f.read()
    medium_block = text.split("  medium:")[1].split("  high:")[0]
    assert "min_ram_gb" not in medium_block


def test_config_keys(cfg):
    assert cfg["llm"]["sampling"]["top_k"] == 20
    assert cfg["embedding"]["idle_unload_seconds"] == 300
