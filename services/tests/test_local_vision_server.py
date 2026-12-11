from __future__ import annotations

import ast
import base64
import json
import os
import struct
import threading
import time
import zlib

import pytest
from fastapi.testclient import TestClient

import local_vision_server as v
from core import vision_busy

SERVICES = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def png(w: int = 8, h: int = 8) -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" * (h * (w + 1)))) + chunk(b"IEND", b""))


def b64(w: int = 8, h: int = 8) -> str:
    return base64.b64encode(png(w, h)).decode()


class FakeProc:
    def __init__(self, rc=None):
        self.pid = os.getpid()  # a live pid so pid_alive() is true
        self.rc = rc
        self.terminated = False

    def poll(self):
        return self.rc

    def terminate(self):
        self.terminated = True
        self.rc = 0

    def wait(self, timeout=None):
        return self.rc

    def kill(self):
        self.rc = -9


class Harness:
    def __init__(self):
        self.events: list = []
        self.chat_texts: list = ["こんにちは"]
        self.chat_gate: threading.Event | None = None
        self.chat_calls = 0
        self.proc_rc = None
        self.chat_bodies: list = []

    def spawn(self, args, **kw):
        self.events.append("spawn")
        self.args, self.spawn_kw = args, kw
        return FakeProc(self.proc_rc)

    def http(self, method, url, body, timeout):
        if url.endswith("/unload"):
            self.events.append("unload:" + url.split(":")[2].split("/")[0])
            return 200, {"unloaded": True}
        if url.endswith("/health"):
            self.events.append("health")
            return 200, {"status": "ok"}
        self.events.append("chat")
        self.chat_calls += 1
        self.chat_bodies.append((body, timeout))
        if self.chat_gate is not None:
            self.chat_gate.wait(5)
        t = self.chat_texts[min(self.chat_calls - 1, len(self.chat_texts) - 1)]
        return 200, {"choices": [{"message": {"content": t}}], "usage": {"completion_tokens": 3}}

    def kill(self, port):
        self.events.append(f"kill:{port}")
        return []


@pytest.fixture
def h(tmp_config_dir, tmp_path, monkeypatch):
    cfgp = os.path.join(tmp_config_dir, "app_config.json")
    cfg = json.load(open(cfgp, encoding="utf-8"))
    cfg["vision"].update({"busy_marker_path": str(tmp_path / "vision.busy"),
                          "binary_dir": str(tmp_path / "bin"), "models_dir": str(tmp_path / "models"),
                          "health_timeout_s": 2, "overall_timeout_ms": 3000})
    json.dump(cfg, open(cfgp, "w", encoding="utf-8"))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / ("llama-server.exe" if os.name == "nt" else "llama-server")).write_text("")
    hs = Harness()
    monkeypatch.setattr(v, "SPAWN", hs.spawn)
    monkeypatch.setattr(v, "HTTP", hs.http)
    monkeypatch.setattr(v, "KILL_PORT", hs.kill)
    v.supervisor = v.Supervisor()
    hs.sup = v.supervisor
    yield hs
    v.supervisor = v.Supervisor()


def post(c, kind="text", img=None):
    return c.post("/ocr", json={"image_b64": img or b64(), "kind": kind})


def test_spawn_only_after_peers_unloaded_and_chat_not_restored(h):
    with TestClient(v.app) as c:
        r = post(c)
        assert r.status_code == 200 and r.json()["text"] == "こんにちは"
        assert set(r.json()) >= {"text", "tokens", "ms"}
    ev = h.events
    assert ev.index("unload:8000") < ev.index("spawn") and ev.index("unload:8001") < ev.index("spawn")
    assert ev.index("kill:8003") < ev.index("spawn")
    # chat LLM never started again by the supervisor: no spawn other than the VLM, no serve call
    assert ev.count("spawn") == 1
    assert "--mmproj" in h.args and "--cache-ram" in h.args and h.args[h.args.index("--host") + 1] == "127.0.0.1"
    body, _ = h.chat_bodies[0]
    assert body["cache_prompt"] is False and body["repeat_penalty"] == 1.05


def test_second_request_reuses_process(h):
    with TestClient(v.app) as c:
        post(c)
        post(c, "photo")
    assert h.events.count("spawn") == 1 and h.chat_calls == 2


def test_invalid_kind_422(h):
    with TestClient(v.app) as c:
        for kind in ("flowchart", "scanned", "page"):
            assert post(c, kind).status_code == 422
    assert h.events == []


def test_oversize_413_without_model(h, tmp_config_dir):
    h.sup.cfg["max_pixels"] = 100
    with TestClient(v.app) as c:
        r = post(c, img=b64(20, 20))
    assert r.status_code == 413
    assert h.events == [] and h.chat_calls == 0


def test_busy_marker_lifecycle_and_stale_ignored(h):
    marker = h.sup._marker()
    with TestClient(v.app) as c:
        post(c)
        assert vision_busy.is_busy(marker, 60) is True
        assert c.get("/health").json()["busy"] is True
        h.sup.last_used = time.time() - 10_000
        assert h.sup.reap_if_idle() is True
    assert vision_busy.is_busy(marker, 60) is False
    vision_busy.mark_busy(marker)
    old = time.time() - 600
    os.utime(marker, (old, old))
    assert vision_busy.is_busy(marker, 60) is False  # crashed supervisor's marker ignored


def test_concurrent_calls_serialize(h):
    h.chat_gate = threading.Event()
    results = []
    with TestClient(v.app) as c:
        def call():
            results.append(post(c).status_code)

        t1 = threading.Thread(target=call)
        t1.start()
        deadline = time.time() + 3
        while h.chat_calls < 1 and time.time() < deadline:
            time.sleep(0.01)
        t2 = threading.Thread(target=call)
        t2.start()
        time.sleep(0.3)
        assert h.chat_calls == 1  # second waits for the single slot
        h.chat_gate.set()
        t1.join(5)
        t2.join(5)
    assert results == [200, 200] and h.chat_calls == 2


def test_idle_reap_kills_process_without_restoring_chat(h):
    with TestClient(v.app) as c:
        post(c)
        proc = h.sup.proc
        assert h.sup.reap_if_idle(now=time.time()) is False  # fresh
        assert h.sup.reap_if_idle(now=time.time() + h.sup.cfg["idle_unload_seconds"] + 1) is True
        assert proc.terminated and h.sup.proc is None
        assert c.get("/health").json()["state"] == "unloaded"
    assert h.events.count("spawn") == 1 and h.events.count("kill:8003") == 1


def test_loop_retries_once_then_fails(h):
    h.chat_texts = ["ああああああああああ", "いいいいいいいいいい"]
    with TestClient(v.app) as c:
        r = post(c)
    assert r.status_code == 200
    assert r.json()["text"] == "" and r.json()["failed"] == "loop"
    assert h.chat_calls == 2
    assert h.chat_bodies[1][0]["temperature"] != h.chat_bodies[0][0]["temperature"]


def test_loop_recovers_on_retry(h):
    h.chat_texts = ["うううううううううううう", "正常な文章です"]
    with TestClient(v.app) as c:
        r = post(c)
    assert r.json()["text"] == "正常な文章です" and h.chat_calls == 2


def test_cold_then_warm_timeout(h):
    with TestClient(v.app) as c:
        post(c)
        post(c)
    assert h.chat_bodies[0][1] == h.sup.cfg["cold_timeout_ms"] / 1000
    assert h.chat_bodies[1][1] == h.sup.cfg["timeout_ms"] / 1000


def test_health_no_pid_leak_and_active_models_clean(h, tmp_config_dir):
    with TestClient(v.app) as c:
        post(c)
        hj = c.get("/health").json()
    assert hj["state"] == "loaded" and "pid" not in hj
    ap = os.path.join(tmp_config_dir, "active_models.json")
    if os.path.exists(ap):
        assert "pid" not in (json.load(open(ap)).get("vision") or {})


def test_missing_vcredist_state(h):
    h.proc_rc = 0xC0000135
    with TestClient(v.app) as c:
        r = post(c)
        assert r.status_code == 503
        assert c.get("/health").json()["state"] == "missing_vcredist"
    assert vision_busy.is_busy(h.sup._marker(), 60) is False


def test_inference_failure_drops_model(h, monkeypatch):
    def boom(*a, **k):
        raise TimeoutError("slow")

    with TestClient(v.app) as c:
        post(c)
        monkeypatch.setattr(h.sup, "_chat", boom)
        assert post(c).status_code == 504
        assert h.sup.proc is None


def test_bind_host_matches_reranker():
    def host_of(fn):
        tree = ast.parse(open(os.path.join(SERVICES, fn), encoding="utf-8").read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "run" and getattr(n.func.value, "id", "") == "uvicorn":
                return [k.value.value for k in n.keywords if k.arg == "host"][0]

    assert host_of("local_vision_server.py") == host_of("local_reranker_server.py")


def test_source_guardrails():
    src = open(os.path.join(SERVICES, "local_vision_server.py"), encoding="utf-8").read()
    for bad in ("os.kill(", "lsof", "os.killpg", "hardware/serve", "Qwen3VL", "8005"):
        assert bad not in src, bad
