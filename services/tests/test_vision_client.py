"""collector/utils/vision_client.py against a stub HTTP server (no model, no real :8005)."""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PATH = os.path.join(ROOT, "georhizome-ai-source", "collector", "utils", "vision_client.py")


def _load():
    spec = importlib.util.spec_from_file_location("vision_client_under_test", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vc = _load()


class Stub:
    """Fake :8005. ``reply`` = (status, json body); records request bodies."""

    def __init__(self, reply=(200, {"text": "テスト", "tokens": 3, "ms": 1})):
        self.reply = reply
        self.requests = []
        stub = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                stub.requests.append((self.path, body))
                status, payload = stub.reply
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


@pytest.fixture
def stub():
    s = Stub()
    yield s
    s.close()


def _client(url, **over):
    cfg = vc._merge(vc.FALLBACKS, {"base_url": url, **over})
    return vc.VisionClient(cfg)


# raster policy --------------------------------------------------------------
def test_raster_policy_skip_upscale_ok():
    assert vc.raster_policy(64, 64)[0] == "skip"
    assert vc.raster_policy(30, 64)[0] == "skip"
    act, f = vc.raster_policy(300, 40)
    assert act == "upscale" and abs(40 * f - 150) < 1e-6
    assert vc.raster_policy(65, 65)[0] == "upscale"
    assert vc.raster_policy(400, 300) == ("ok", 1.0)


def test_no_tiling_function():
    assert not hasattr(vc, "tile_image")


# verification ---------------------------------------------------------------
AREA = 300 * 100  # 300 units of 100px2 -> 0.2 chars/100px2 == 60 chars


def test_verify_accepts_calibrated_densities():
    for density in (0.112, 0.125):
        n = int(density * AREA / 100)
        ok, _ = vc.verify_picture("あ" * 0 + "".join(chr(0x4E00 + i) for i in range(n)), "text", AREA)
        assert ok, density


def test_verify_rejects_dense_text():
    n = int(0.21 * AREA / 100) + 1
    ok, why = vc.verify_picture("".join(chr(0x4E00 + i) for i in range(n)), "text", AREA)
    assert not ok and why == "density"


def test_verify_rejects_empty_loop_offcharset_longphoto():
    assert vc.verify_picture("  ", "text", AREA) == (False, "empty")
    assert vc.verify_picture("ああああああああああ", "text", 10**6) == (False, "loop")
    ok, why = vc.verify_picture("日本語" + "Привет" * 3, "text", 10**6)
    assert not ok and why == "off_charset"
    ok, why = vc.verify_picture("".join(chr(0x4E00 + i) for i in range(401)), "photo", 10**6)
    assert not ok and why == "photo_too_long"
    assert vc.verify_picture("猫が座っている写真です。", "photo", 10**6)[0]


def test_verify_nfkc_applied():
    assert vc.verify_picture("ＡＢＣ　あいう", "text", 10**6)[0]


# classify -------------------------------------------------------------------
def test_classify_text_and_photo():
    PIL = pytest.importorskip("PIL.Image")
    import PIL.Image as I

    gray = I.new("RGB", (80, 80), (255, 255, 255))
    assert vc.classify_kind(gray, 0.0) == "text"
    color = I.effect_noise((80, 80), 100).convert("RGB")
    r, g, b = color.split()
    photo = I.merge("RGB", (r, g.point(lambda v: 255 - v), b.point(lambda v: v // 3)))
    assert vc.color_variance(photo) >= vc.FALLBACKS["kind_classification"]["photo_min_color_variance"]
    assert vc.classify_kind(photo, 0.0) == "photo"
    assert vc.classify_kind(photo, 0.3) == "text"  # text overlaps -> not a photo


def test_covered_by_native():
    assert vc.covered_by_native(0.6) and not vc.covered_by_native(0.2)


# client ---------------------------------------------------------------------
def test_call_ok_posts_kind_and_base64(stub):
    c = _client(stub.url)
    assert c.call(b"png", "text") == "テスト"
    path, body = stub.requests[0]
    assert path == "/ocr" and body["kind"] == "text"
    assert base64.b64decode(body["image_b64"]) == b"png"


def test_call_unreachable_returns_none_and_disables():
    c = _client("http://127.0.0.1:1")
    assert c.call(b"x", "text") is None
    assert c.disabled and c.reason == "unreachable"
    assert c.call(b"x", "text") is None  # no further attempts
    assert c.calls == 1


@pytest.mark.parametrize("reply", [(504, {"detail": "x"}), (422, {}), (200, {"text": "", "failed": "loop"}), (200, ["bad"])])
def test_call_failures_return_none(reply):
    s = Stub(reply)
    try:
        c = _client(s.url)
        assert c.call(b"x", "text") is None
    finally:
        s.close()


def test_503_disables():
    s = Stub((503, {"detail": "vision busy"}))
    try:
        c = _client(s.url)
        assert c.call(b"x", "text") is None and c.disabled
    finally:
        s.close()


def test_consecutive_failures_disable():
    s = Stub((504, {}))
    try:
        c = _client(s.url, max_consecutive_failures=2)
        c.call(b"x", "text")
        assert not c.disabled
        c.call(b"x", "text")
        assert c.disabled
    finally:
        s.close()


def test_read_rejects_looping_text():
    s = Stub((200, {"text": "ああああああああああ"}))
    try:
        c = _client(s.url)
        assert c.read(b"x", "text", 10**6) is None
        assert c.reason == "rejected_loop"
    finally:
        s.close()


def test_read_returns_nfkc_text(stub):
    stub.reply = (200, {"text": " ＡＢＣ測量 "})
    assert _client(stub.url).read(b"x", "text", 10**6) == "ABC測量"


def test_unload_best_effort(stub):
    assert _client(stub.url).unload() is True
    assert _client("http://127.0.0.1:1").unload() is False


def test_base_url_env_then_config_then_docker_host(monkeypatch):
    monkeypatch.delenv("VISION_BASE_PATH", raising=False)
    assert vc.base_url({"base_url": "", "port": 8005}) == "http://host.docker.internal:8005"
    assert vc.base_url({"base_url": "http://h:1/"}) == "http://h:1"
    monkeypatch.setenv("VISION_BASE_PATH", "http://e:2/")
    assert vc.base_url({"base_url": "http://h:1"}) == "http://e:2"


def test_load_vision_config_reads_repo_config():
    cfg = vc.load_vision_config()
    assert cfg["small_raster"]["skip_max_side_px"] == 64
    assert cfg["flowchart_edge_source"] == "geometry"
