from __future__ import annotations

import json
import os
import sys

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "installers"))

import georhizome_setup as gs  # noqa: E402

@pytest.fixture(autouse=True)
def _no_vision_network(monkeypatch):
    """Legacy download tests never touch the vision step (it would fetch llama.cpp)."""
    monkeypatch.setenv("GEORHIZOME_SKIP_VISION", "1")


DEF_FILE = "Q8_0-00001-of-00002.gguf"
OLD = "Qwen3.5" + "-0.8B-Japanese-SFT-v2-Q4_K_M.gguf"


def _am(d, model_id):
    p = os.path.join(d, "active_models.json")
    json.dump({"generative": {"model_id": model_id, "name": model_id, "port": 8003, "pid": 1}}, open(p, "w"))
    return p


def test_default_artifacts(tmp_config_dir):
    a = gs.default_artifacts(tmp_config_dir)
    assert a["llm_file"] == DEF_FILE and a["embedding"] == "cl-nagoya/ruri-v3-310m"
    assert a["reranker"] == "cl-nagoya/ruri-v3-reranker-310m"


def test_llm_file_prefers_active_custom_and_skips_legacy(tmp_config_dir):
    _am(tmp_config_dir, "custom.gguf")
    assert gs.resolve_llm_file(tmp_config_dir) == "custom.gguf"
    _am(tmp_config_dir, OLD)
    assert gs.resolve_llm_file(tmp_config_dir) == DEF_FILE
    os.remove(os.path.join(tmp_config_dir, "active_models.json"))
    assert gs.resolve_llm_file(tmp_config_dir) == DEF_FILE


def test_migrate_only_legacy(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: 16.0)
    env = tmp_path / ".env"
    env.write_text(f"X=1\nGENERIC_OPEN_AI_MODEL_PREF={OLD}\n", encoding="utf-8")
    am = _am(tmp_config_dir, OLD)
    res = gs.migrate(str(env), tmp_config_dir)
    assert res == {"env": True, "active_models": True}
    assert f"GENERIC_OPEN_AI_MODEL_PREF={DEF_FILE}" in env.read_text(encoding="utf-8")
    g = json.load(open(am))["generative"]
    assert g["model_id"] == DEF_FILE and "pid" not in g
    budget = "".join(f"{k}={v}\n" for k, v in gs.token_budget(gs.current_profile(tmp_config_dir)).items())
    sp = (f"SPARSE_BASE_PATH={gs.sparse_base_path(tmp_config_dir)}\n"
          f"VISION_BASE_PATH={gs.vision_base_path(tmp_config_dir)}\n")
    env.write_text("GENERIC_OPEN_AI_MODEL_PREF=mine.gguf\n" + budget + sp, encoding="utf-8")
    _am(tmp_config_dir, "mine.gguf")
    assert gs.migrate(str(env), tmp_config_dir) == {"env": False, "active_models": False}
    assert env.read_text(encoding="utf-8") == "GENERIC_OPEN_AI_MODEL_PREF=mine.gguf\n" + budget + sp


def test_write_env_no_bom_and_keeps_existing(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "CONFIG_DIR", tmp_config_dir)
    env = tmp_path / "server" / ".env"
    assert gs.cmd_write_env(str(env)) == 0
    raw = env.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw
    assert f"GENERIC_OPEN_AI_MODEL_PREF={DEF_FILE}".encode() in raw
    env.write_text("CUSTOM=1\n")
    gs.cmd_write_env(str(env))
    assert env.read_text() == "CUSTOM=1\n"


def test_gguf_shards():
    assert gs.gguf_shards("a.gguf") == ["a.gguf"]
    assert gs.gguf_shards("Q8_0-00001-of-00002.gguf") == ["Q8_0-00001-of-00002.gguf", "Q8_0-00002-of-00002.gguf"]


def _mock_ram(monkeypatch, gb):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: gb)
    monkeypatch.setattr(gs, "IS_APPLE_SILICON", True)


def test_llm_args_low_and_high(tmp_config_dir, monkeypatch, capsys):
    monkeypatch.setattr(gs, "CONFIG_DIR", tmp_config_dir)
    _mock_ram(monkeypatch, 8.0)
    assert gs.cmd_llm_args() == 0
    out = capsys.readouterr().out.strip()
    # Thinking chat template (llm.chat_template) is passed on every tier, also degraded.
    tpl = gs.ram_profile.resolve_chat_template(gs.ram_profile.load_app_config(gs.current_profile.__defaults__[0]),
                                               gs.current_profile.__defaults__[0])
    assert tpl is not None
    ct = f"--chat_format hf-tokenizer-config --hf_tokenizer_config_path {tpl['path']}"
    assert out == f"--n_ctx 8192 --logits_all False {ct} --type_k 8 --type_v 8 --flash_attn True"
    gs.cmd_llm_args(degrade=True)
    assert capsys.readouterr().out.strip() == f"--n_ctx 8192 --logits_all False {ct}"
    _mock_ram(monkeypatch, 16.0)
    gs.cmd_llm_args()
    assert capsys.readouterr().out.strip() == f"--n_ctx 16384 --logits_all False {ct}"


def test_write_env_and_migrate_token_budget(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "CONFIG_DIR", tmp_config_dir)
    _mock_ram(monkeypatch, 8.0)
    env = tmp_path / ".env"
    gs.cmd_write_env(str(env))
    t = env.read_text()
    assert "GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT=5600" in t and "GENERIC_OPEN_AI_MAX_TOKENS=2048" in t
    old = tmp_path / "old.env"
    old.write_text("CUSTOM=1\nGENERIC_OPEN_AI_MODEL_TOKEN_LIMIT=16384")
    assert gs.migrate(str(old), tmp_config_dir)["env"] is True
    t1 = old.read_text()
    assert "CUSTOM=1" in t1 and "GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT=5600" in t1 and "GENERIC_OPEN_AI_MAX_TOKENS=2048" in t1
    assert t1.count("TOKEN_LIMIT") == 1
    assert gs.migrate(str(old), tmp_config_dir)["env"] is False  # idempotent
    assert old.read_text() == t1


_LOOP_KEYS = ("GENERIC_OPEN_AI_BASE_PATH", "EMBEDDING_BASE_PATH", "HARDWARE_SERVER_URL")


def _budget_text(cfg):
    return "".join(f"{k}={v}\n" for k, v in gs.token_budget(gs.current_profile(cfg)).items()) + f"SPARSE_BASE_PATH={gs.sparse_base_path(cfg)}\n"


def test_migrate_rewrites_loopback_generic_base_path(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: 16.0)
    env = tmp_path / ".env"
    env.write_text("GENERIC_OPEN_AI_BASE_PATH=http://127.0.0.1:8003/v1\n" + _budget_text(tmp_config_dir), encoding="utf-8")
    res = gs.migrate(str(env), tmp_config_dir)
    assert res["env"] is True
    out = env.read_text(encoding="utf-8")
    assert "GENERIC_OPEN_AI_BASE_PATH=http://host.docker.internal:8003/v1" in out
    assert "127.0.0.1" not in out


def test_migrate_rewrites_loopback_embedding_and_hardware(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: 16.0)
    env = tmp_path / ".env"
    env.write_text(
        "EMBEDDING_BASE_PATH=http://localhost:8000/v1\nHARDWARE_SERVER_URL=http://127.0.0.1:8002\n" + _budget_text(tmp_config_dir),
        encoding="utf-8",
    )
    assert gs.migrate(str(env), tmp_config_dir)["env"] is True
    out = env.read_text(encoding="utf-8")
    assert "EMBEDDING_BASE_PATH=http://host.docker.internal:8000/v1" in out
    assert "HARDWARE_SERVER_URL=http://host.docker.internal:8002" in out
    assert "localhost" not in out and "127.0.0.1" not in out


def test_migrate_loopback_idempotent_and_leaves_other_lines(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: 16.0)
    env = tmp_path / ".env"
    env.write_text(
        "# note 127.0.0.1 stays\nOTHER_URL=http://127.0.0.1:9\nGENERIC_OPEN_AI_BASE_PATH=http://127.0.0.1:8003/v1\n" + _budget_text(tmp_config_dir),
        encoding="utf-8",
    )
    assert gs.migrate(str(env), tmp_config_dir)["env"] is True
    out = env.read_text(encoding="utf-8")
    assert "# note 127.0.0.1 stays" in out and "OTHER_URL=http://127.0.0.1:9" in out
    assert gs.migrate(str(env), tmp_config_dir)["env"] is False
    assert env.read_text(encoding="utf-8") == out


def test_env_text_has_no_loopback(tmp_config_dir):
    t = gs.env_text(tmp_config_dir)
    assert "127.0.0.1" not in t
    for k in _LOOP_KEYS:
        assert any(l.startswith(k + "=http://host.docker.internal:") for l in t.splitlines())


SPLIT = "Q8_0-00001-of-00002.gguf"


def test_llm_path_missing_shard(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gs, "resolve_llm_file", lambda *a, **k: SPLIT)
    (tmp_path / SPLIT).write_bytes(b"")
    assert gs.cmd_llm_path(str(tmp_path)) == 1
    cap = capsys.readouterr()
    assert "Q8_0-00002-of-00002.gguf" in cap.err and "shard(s) missing" in cap.err


def test_llm_path_all_shards(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gs, "resolve_llm_file", lambda *a, **k: SPLIT)
    for f in gs.gguf_shards(SPLIT):
        (tmp_path / f).write_bytes(b"")
    assert gs.cmd_llm_path(str(tmp_path)) == 0
    assert capsys.readouterr().out.strip() == str(tmp_path / SPLIT)


def test_llm_path_single_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gs, "resolve_llm_file", lambda *a, **k: "a.gguf")
    assert gs.cmd_llm_path(str(tmp_path)) == 1
    (tmp_path / "a.gguf").write_bytes(b"")
    assert gs.cmd_llm_path(str(tmp_path)) == 0


def test_default_artifacts_sparse_from_config(tmp_config_dir):
    a = gs.default_artifacts(tmp_config_dir)
    cfg = json.load(open(os.path.join(tmp_config_dir, "app_config.json")))
    assert a["sparse"] == cfg["sparse"]["model_name"]
    assert a["sparse_revision"] == cfg["sparse"]["revision"]


def test_env_text_has_sparse_base_path(tmp_config_dir):
    t = gs.env_text(tmp_config_dir)
    assert "SPARSE_BASE_PATH=http://host.docker.internal:8004/v1" in t.splitlines()


def test_migrate_sparse_base_path(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: 16.0)
    env = tmp_path / ".env"
    env.write_text("SPARSE_BASE_PATH=http://127.0.0.1:8004/v1\n")
    gs.migrate(str(env), tmp_config_dir)
    assert "SPARSE_BASE_PATH=http://host.docker.internal:8004/v1" in env.read_text().splitlines()
    env.write_text("VECTOR_DB=lancedb\n")
    gs.migrate(str(env), tmp_config_dir)
    assert "SPARSE_BASE_PATH=http://host.docker.internal:8004/v1" in env.read_text().splitlines()
    gs.migrate(str(env), tmp_config_dir)
    assert env.read_text().count("SPARSE_BASE_PATH") == 1


REVS = {"embedding": "a" * 40, "reranker": "b" * 40, "llm": "c" * 40}


def _pin(cfg_dir, **overrides):
    path = os.path.join(cfg_dir, "app_config.json")
    cfg = json.load(open(path, encoding="utf-8"))
    for k, v in {**REVS, **overrides}.items():
        if v is None:
            cfg[k].pop("revision", None)
        else:
            cfg[k]["revision"] = v
    json.dump(cfg, open(path, "w", encoding="utf-8"))


def test_default_artifacts_revisions(tmp_config_dir):
    _pin(tmp_config_dir)
    a = gs.default_artifacts(tmp_config_dir)
    assert (a["embedding_revision"], a["reranker_revision"], a["llm_revision"]) == tuple(REVS.values())


def test_download_pinned_revisions_and_failure(tmp_config_dir, tmp_path, monkeypatch):
    import huggingface_hub as hh
    _pin(tmp_config_dir)
    calls, files = [], []
    monkeypatch.setattr(hh, "snapshot_download", lambda repo, **kw: calls.append((repo, kw.get("revision"))))
    monkeypatch.setattr(hh, "hf_hub_download", lambda **kw: files.append((kw["filename"], kw.get("revision"))))
    real = gs.default_artifacts
    monkeypatch.setattr(gs, "default_artifacts", lambda config_dir=tmp_config_dir: real(config_dir))
    a = real(tmp_config_dir)
    md_ = tmp_path / "m"
    md_.mkdir()
    for f in gs.gguf_shards(a["llm_file"]):
        (md_ / f).write_text("x")
    assert gs.cmd_download(str(md_)) == 0
    assert (a["embedding"], REVS["embedding"]) in calls
    assert (a["reranker"], REVS["reranker"]) in calls
    assert (a["sparse"], a["sparse_revision"]) in calls
    assert files and all(r == REVS["llm"] for _, r in files)
    assert len(files) == len(gs.gguf_shards(a["llm_file"]))

    def boom(repo, **kw):
        if kw.get("revision"):
            raise OSError("net")
    monkeypatch.setattr(hh, "snapshot_download", boom)
    assert gs.cmd_download(str(md_)) != 0


@pytest.mark.parametrize("key", ["embedding", "reranker", "llm"])
def test_download_fails_when_revision_missing(key, tmp_config_dir, tmp_path, monkeypatch, capsys):
    import huggingface_hub as hh
    _pin(tmp_config_dir, **{key: None})
    called = []
    monkeypatch.setattr(hh, "snapshot_download", lambda *a, **k: called.append(a))
    monkeypatch.setattr(hh, "hf_hub_download", lambda **k: called.append(k))
    real = gs.default_artifacts
    monkeypatch.setattr(gs, "default_artifacts", lambda config_dir=tmp_config_dir: real(config_dir))
    assert gs.cmd_download(str(tmp_path / "m")) == 1
    assert f"config {key}.revision missing" in capsys.readouterr().err
    assert not called


# ── vision step (phase 21, R3) ─────────────────────────────────────────────────────────
import hashlib  # noqa: E402
import io  # noqa: E402
import tarfile  # noqa: E402
import zipfile  # noqa: E402


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _zip_bytes(members, wrapper=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(wrapper + name, data)
    return buf.getvalue()


def _tar_bytes(members, wrapper="", links=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        if wrapper:  # real llama.cpp tarballs list the wrapper dir itself first
            ti = tarfile.TarInfo(wrapper)
            ti.type, ti.mode = tarfile.DIRTYPE, 0o755
            t.addfile(ti)
        for name, data in members.items():
            ti = tarfile.TarInfo(wrapper + name)
            ti.size, ti.mode = len(data), 0o644
            t.addfile(ti, io.BytesIO(data))
        for name, target in (links or {}).items():
            ti = tarfile.TarInfo(wrapper + name)
            ti.type, ti.linkname = tarfile.SYMTYPE, target
            t.addfile(ti)
    return buf.getvalue()


def _vision_cfg(config_dir, tmp_path, archive: bytes, key="windows", **over):
    p = os.path.join(config_dir, "app_config.json")
    app = json.load(open(p))
    v = app["vision"]
    v["binary_dir"] = str(tmp_path / "bin")
    v["llama_cpp_asset_sha256"][key] = _sha(archive)
    v.update(over)
    json.dump(app, open(p, "w"))
    return v


def _fake_net(monkeypatch, archive: bytes, urls=None):
    def opener(req, timeout=0):
        if urls is not None:
            urls.append((req.full_url, dict(req.header_items())))
        return _Resp(archive)

    monkeypatch.setattr(gs.urllib.request, "urlopen", opener)


@pytest.mark.parametrize("var", ["CI", "GITHUB_ACTIONS", "GEORHIZOME_SKIP_VISION"])
def test_vision_skipped_under_ci(var, tmp_config_dir, tmp_path, monkeypatch, capsys):
    import huggingface_hub as hh
    for k in ("CI", "GITHUB_ACTIONS", "GEORHIZOME_SKIP_VISION"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv(var, "true")
    called = []
    monkeypatch.setattr(hh, "hf_hub_download", lambda **k: called.append(k))
    monkeypatch.setattr(gs.urllib.request, "urlopen", lambda *a, **k: called.append("net"))
    assert gs.download_vision(str(tmp_path / "m"), tmp_config_dir) is False
    assert not called and "skipped" in capsys.readouterr().out


def test_vision_not_skipped_when_flag_is_zero(monkeypatch):
    for k in ("CI", "GITHUB_ACTIONS", "GEORHIZOME_SKIP_VISION"):
        monkeypatch.delenv(k, raising=False)
    assert gs.vision_skipped({"CI": "0", "GITHUB_ACTIONS": "false"}) is None
    assert gs.vision_skipped({"GITHUB_ACTIONS": "true"}) == "GITHUB_ACTIONS"


def test_vision_models_sha_mismatch_warns_removes_file_and_cmd_download_rc0(tmp_config_dir, tmp_path, monkeypatch, capsys):
    import huggingface_hub as hh
    for k in ("CI", "GITHUB_ACTIONS", "GEORHIZOME_SKIP_VISION"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    archive = _zip_bytes({"llama-server.exe": b"MZ"})
    v = _vision_cfg(tmp_config_dir, tmp_path, archive)
    _pin(tmp_config_dir)
    p = os.path.join(tmp_config_dir, "app_config.json")
    app = json.load(open(p))
    app["vision"].update(v)
    json.dump(app, open(p, "w"))
    md_ = tmp_path / "m"
    md_.mkdir()
    real = gs.default_artifacts
    monkeypatch.setattr(gs, "default_artifacts", lambda config_dir=tmp_config_dir: real(config_dir))
    monkeypatch.setattr(gs, "CONFIG_DIR", tmp_config_dir)
    a = real(tmp_config_dir)
    for f in gs.gguf_shards(a["llm_file"]):
        (md_ / f).write_text("x")
    monkeypatch.setattr(hh, "snapshot_download", lambda *a, **k: None)

    def hf(**kw):  # core shards fine, vision files tampered
        if kw["filename"] in (v["llm_file"], v["mmproj_file"]):
            open(os.path.join(kw["local_dir"], kw["filename"]), "wb").write(b"tampered")

    monkeypatch.setattr(hh, "hf_hub_download", hf)
    monkeypatch.setattr(gs.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(gs.pc, "IS_WINDOWS", True)
    _fake_net(monkeypatch, archive)
    assert gs.cmd_download(str(md_)) == 0
    out = capsys.readouterr().out
    assert "[WARN] vision model" in out and "sha256 mismatch" in out
    assert not (md_ / v["llm_file"]).exists() and not (md_ / v["mmproj_file"]).exists()


def test_vision_failure_cannot_fail_core_install(tmp_config_dir, tmp_path, monkeypatch):
    import huggingface_hub as hh
    _pin(tmp_config_dir)
    real = gs.default_artifacts
    monkeypatch.setattr(gs, "default_artifacts", lambda config_dir=tmp_config_dir: real(config_dir))
    monkeypatch.setattr(hh, "snapshot_download", lambda *a, **k: None)
    monkeypatch.setattr(hh, "hf_hub_download", lambda **k: None)
    monkeypatch.setattr(gs, "download_vision", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    md_ = tmp_path / "m"
    md_.mkdir()
    for f in gs.gguf_shards(real(tmp_config_dir)["llm_file"]):
        (md_ / f).write_text("x")
    assert gs.cmd_download(str(md_)) == 0


def test_vision_models_download_ok_and_idempotent(tmp_config_dir, tmp_path, monkeypatch):
    import huggingface_hub as hh
    app = json.load(open(os.path.join(tmp_config_dir, "app_config.json")))["vision"]
    blobs = {app["llm_file"]: b"llm", app["mmproj_file"]: b"proj"}
    cfg = dict(app, llm_sha256=_sha(b"llm"), mmproj_sha256=_sha(b"proj"))
    calls = []

    def hf(**kw):
        calls.append(kw)
        open(os.path.join(kw["local_dir"], kw["filename"]), "wb").write(blobs[kw["filename"]])

    monkeypatch.setattr(hh, "hf_hub_download", hf)
    md_ = str(tmp_path / "m")
    assert gs.download_vision_models(cfg, md_, 30, 3) is True
    assert [c["revision"] for c in calls] == [cfg["revision"]] * 2
    assert gs.download_vision_models(cfg, md_, 30, 3) is True
    assert len(calls) == 2  # present + verified: no second download


def test_llama_cpp_install_windows_zip_verified_before_extract(tmp_config_dir, tmp_path, monkeypatch):
    archive = _zip_bytes({"llama-server.exe": b"MZ", "ggml.dll": b"d"})
    v = _vision_cfg(tmp_config_dir, tmp_path, archive)
    urls = []
    _fake_net(monkeypatch, archive, urls)
    assert gs.install_llama_cpp(v, "windows", 30, 3) is True
    assert (tmp_path / "bin" / "llama-server.exe").read_bytes() == b"MZ"
    assert (tmp_path / "bin" / ".pinned").read_text().split()[0] == v["llama_cpp_tag"]
    url, headers = urls[0]
    assert url.startswith("https://github.com/ggml-org/llama.cpp/releases/download/%s/" % v["llama_cpp_tag"])
    assert url.endswith("-bin-win-cpu-x64.zip")
    assert not {k.lower() for k in headers} & {"authorization", "x-api-key"}
    urls.clear()
    assert gs.install_llama_cpp(v, "windows", 30, 3) is True  # pinned: nothing fetched again
    assert urls == []


def test_llama_cpp_install_macos_tar_strips_wrapper_and_sets_exec(tmp_config_dir, tmp_path, monkeypatch):
    archive = _tar_bytes({"llama-server": b"\xcf\xfa", "libllama.0.dylib": b"x"}, wrapper="llama-b12977/",
                         links={"libllama.dylib": "libllama.0.dylib"})
    v = _vision_cfg(tmp_config_dir, tmp_path, archive, key="macos_arm64")
    _fake_net(monkeypatch, archive)
    assert gs.install_llama_cpp(v, "macos_arm64", 30, 3) is True
    exe = tmp_path / "bin" / "llama-server"
    assert exe.is_file() and os.access(exe, os.X_OK)
    assert os.path.islink(tmp_path / "bin" / "libllama.dylib")


def test_llama_cpp_sha_mismatch_installs_nothing(tmp_config_dir, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    archive = _zip_bytes({"llama-server.exe": b"MZ"})
    v = _vision_cfg(tmp_config_dir, tmp_path, archive)
    _fake_net(monkeypatch, _zip_bytes({"llama-server.exe": b"EVIL"}))
    assert gs.install_llama_cpp(v, "windows", 30, 3) is False
    assert not (tmp_path / "bin").exists()
    assert "sha256 mismatch" in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["zip", "tar", "tar_link", "abs"])
def test_archive_path_traversal_rejected(kind, tmp_path):
    if kind == "zip":
        arc, data = "a.zip", _zip_bytes({"../evil.txt": b"x", "llama-server.exe": b"y"})
    elif kind == "tar":
        arc, data = "a.tar.gz", _tar_bytes({"../evil.txt": b"x"})
    elif kind == "abs":
        arc, data = "a.tar.gz", _tar_bytes({"/etc/evil": b"x"})
    else:
        arc, data = "a.tar.gz", _tar_bytes({"ok": b"x"}, links={"link": "../../outside"})
    (tmp_path / arc).write_bytes(data)
    with pytest.raises(ValueError):
        gs.extract_archive(str(tmp_path / arc), str(tmp_path / "out"))
    assert not (tmp_path / "evil.txt").exists()


def test_platform_key(monkeypatch):
    monkeypatch.setattr(gs.pc, "IS_WINDOWS", False)
    monkeypatch.setattr(gs.sys, "platform", "darwin")
    monkeypatch.setattr(gs.platform, "machine", lambda: "arm64")
    assert gs.platform_key() == "macos_arm64"
    monkeypatch.setattr(gs.platform, "machine", lambda: "x86_64")
    assert gs.platform_key() is None
    monkeypatch.setattr(gs.pc, "IS_WINDOWS", True)
    monkeypatch.setattr(gs.platform, "machine", lambda: "AMD64")
    assert gs.platform_key() == "windows"


def test_env_text_and_migrate_vision_base_path(tmp_config_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(gs.ram_profile, "detect_ram_gb", lambda: 16.0)
    assert "VISION_BASE_PATH=http://host.docker.internal:8005" in gs.env_text(tmp_config_dir).splitlines()
    env = tmp_path / ".env"
    env.write_text("VISION_BASE_PATH=http://127.0.0.1:8005\n", encoding="utf-8")
    gs.migrate(str(env), tmp_config_dir)
    assert "VISION_BASE_PATH=http://host.docker.internal:8005" in env.read_text().splitlines()
    env.write_text("X=1\n", encoding="utf-8")
    gs.migrate(str(env), tmp_config_dir)
    assert "VISION_BASE_PATH=http://host.docker.internal:8005" in env.read_text().splitlines()


def test_no_tokens_in_helper():
    src = open(os.path.join(REPO, "installers", "georhizome_setup.py"), encoding="utf-8").read()
    for bad in ("Authorization", "GHCR_READ_TOKEN", "docker login"):
        assert bad not in src
