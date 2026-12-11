#!/usr/bin/env python3
"""
Lazy llama-server supervisor for the picture reader VLM (Qwen3-VL, D6/D15/D16/D17).

- Binds immediately; llama-server (with --mmproj) is spawned on the first POST /ocr and
  killed after ``vision.idle_unload_seconds`` of idleness. One image at a time (single slot).
- Before every spawn the peers (``vision.peers_unload``) are unloaded: embed/rerank via
  POST /unload, the chat LLM (``vision.peer_kill_ports``) is stopped and NOT re-served
  (R1: the server reloads it lazily). A busy marker (core.vision_busy) is kept fresh while the
  VLM owns memory so embed/rerank refuse lazy reloads with 503 vision_busy (W1).
- Scope is pictures only (D18): kind is "text" or "photo".
- Every parameter (port, files, tags, sampling, prompts, caps, timeouts, loop guard) is read
  from config/app_config.json ``vision`` via vision_state.load_vision_config; the documented
  fallbacks live in vision_state.DEFAULTS. Nothing is hardcoded here.
- The supervisor never writes pid/alive anywhere (active_models.json carries no liveness).
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from core import vision_busy
from core.config_io import get_config_dir
from core.platform_compat import IS_WINDOWS, detached_popen_kwargs, kill_port_listeners, pid_alive, which_tool
from vision_state import load_vision_config

REAPER_TICK_S = 5.0
LOCAL_HOST = "127.0.0.1"  # host-side only: llama-server child bind and peer unload calls
VCREDIST_EXIT_CODES = (0xC0000135, 0xC0000135 - 2**32)

# Injection hooks for tests (None = real implementation).
SPAWN: Optional[Callable[..., Any]] = None
HTTP: Optional[Callable[..., Tuple[int, Any]]] = None
KILL_PORT: Optional[Callable[[int], Any]] = None


class OcrRequest(BaseModel):
    image_b64: str
    kind: Literal["text", "photo"]
    lang: Optional[str] = None


def http_request(method: str, url: str, body: Optional[Dict[str, Any]], timeout: float) -> Tuple[int, Any]:
    """Tiny JSON HTTP helper. Returns (status, parsed-json-or-None); raises OSError on transport failure."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return status, None


def _http(*a: Any, **kw: Any) -> Tuple[int, Any]:
    return (HTTP or http_request)(*a, **kw)


def _kill_port(port: int) -> Any:
    return (KILL_PORT or kill_port_listeners)(port)


def image_size(raw: bytes) -> Optional[Tuple[int, int]]:
    """(width, height) from PNG/JPEG headers without decoding pixels; PIL fallback; None if unreadable."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n" and len(raw) >= 24:
        w, h = struct.unpack(">II", raw[16:24])
        return w, h
    if raw[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(raw):
            if raw[i] != 0xFF:
                i += 1
                continue
            marker = raw[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                i += 1 if marker == 0xFF else 2
                continue
            seg = struct.unpack(">H", raw[i + 2:i + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", raw[i + 5:i + 9])
                return w, h
            i += 2 + seg
        return None
    try:  # other formats (webp, gif...): PIL reads the header lazily
        import io

        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return None


def has_loop(text: str, guards: List[Dict[str, Any]]) -> bool:
    t = re.sub(r"\s+", "", text or "")
    for g in guards:
        lo, hi, n = int(g["min_repeat_len"]), int(g["max_repeat_len"]), int(g["min_repeats"])
        for length in range(lo, hi + 1):
            if re.search(r"(.{%d})\1{%d,}" % (length, n - 1), t):
                return True
    return False


class Supervisor:
    def __init__(self) -> None:
        self.config_dir = get_config_dir()
        self.cfg: Dict[str, Any] = load_vision_config(self.config_dir)
        self.proc: Any = None
        self.state = "unloaded"
        self.last_used = 0.0
        self.error: Optional[str] = None
        self.cold = True
        self._load_lock = threading.Lock()
        self.infer_slot = threading.Semaphore(1)

    # ---- paths / ports
    def internal_port(self) -> int:
        return int(self.cfg["port"]) + int(self.cfg["internal_port_offset"])

    def internal_url(self) -> str:
        return f"http://{LOCAL_HOST}:{self.internal_port()}"

    def _binary(self) -> Optional[str]:
        name = "llama-server.exe" if IS_WINDOWS else "llama-server"
        cand = os.path.join(os.path.expanduser(str(self.cfg["binary_dir"])), name)
        if os.path.isfile(cand):
            return cand
        return which_tool("llama-server")

    def _model_paths(self) -> Tuple[str, str]:
        d = os.path.expanduser(str(self.cfg["models_dir"]))
        return os.path.join(d, self.cfg["llm_file"]), os.path.join(d, self.cfg["mmproj_file"])

    def _marker(self) -> str:
        return os.path.expanduser(str(self.cfg["busy_marker_path"]))

    def _mark_busy(self) -> None:
        try:
            vision_busy.mark_busy(self._marker())
        except OSError as e:
            print(f"[Vision Warning] busy marker: {e}", flush=True)

    # ---- lifecycle
    def _alive(self) -> bool:
        p = self.proc
        return p is not None and p.poll() is None and pid_alive(getattr(p, "pid", None))

    def _unload_peers(self) -> None:
        kill = {int(x) for x in self.cfg.get("peer_kill_ports", [])}
        for port in self.cfg.get("peers_unload", []):
            port = int(port)
            try:
                if port in kill:
                    _kill_port(port)  # chat LLM: stopped, never re-served here (R1)
                else:
                    _http("POST", f"http://{LOCAL_HOST}:{port}/unload", {}, 10.0)
            except Exception as e:  # noqa: BLE001  (peer not running is fine)
                print(f"[Vision] peer {port} unload skipped: {type(e).__name__}", flush=True)

    def _spawn(self) -> None:
        binary = self._binary()
        llm, mmproj = self._model_paths()
        if not binary:
            raise RuntimeError("missing_binary")
        if not (os.path.isfile(llm) and os.path.isfile(mmproj)) and SPAWN is None:
            raise RuntimeError("missing_model")
        c = self.cfg
        args = [binary, "-m", llm, "--mmproj", mmproj, "--host", LOCAL_HOST, "--port", str(self.internal_port()),
                "-c", str(c["ctx"]), "-np", str(c["parallel"]), "-t", str(c["threads"]),
                "--image-min-tokens", str(c["image_min_tokens"]), "--image-max-tokens", str(c["image_max_tokens"]),
                "--no-webui", "--cache-ram", str(c["cache_ram"])]
        _kill_port(self.internal_port())  # stale child from a crashed supervisor
        popen = SPAWN or subprocess.Popen
        self.proc = popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          **detached_popen_kwargs())

    def _wait_ready(self) -> None:
        deadline = time.time() + float(self.cfg["health_timeout_s"])
        while time.time() < deadline:
            rc = self.proc.poll()
            if rc is not None:
                if rc in VCREDIST_EXIT_CODES:
                    raise RuntimeError("missing_vcredist")
                raise RuntimeError(f"llama-server exited rc={rc}")
            try:
                status, _ = _http("GET", self.internal_url() + "/health", None, 3.0)
                if status == 200:
                    return
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.5)
        raise RuntimeError("health_timeout")

    def ensure_loaded(self) -> None:
        if self._alive() and self.state == "loaded":
            return
        with self._load_lock:
            if self._alive() and self.state == "loaded":
                return
            self.cfg = load_vision_config(self.config_dir)
            self.state = "loading"
            self.error = None
            self._mark_busy()  # before peer unload so lazy reloads are refused from now on
            try:
                self._unload_peers()
                self._spawn()
                self._wait_ready()
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                self._terminate()
                self.state = "missing_vcredist" if msg == "missing_vcredist" else "error"
                self.error = msg
                vision_busy.clear_busy(self._marker())
                print(f"[Vision Error] load failed: {msg}", flush=True)
                raise
            self.cold = True
            self.state = "loaded"
            print("[Vision] llama-server ready", flush=True)

    def _terminate(self) -> None:
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.terminate()
                p.wait(timeout=10)
            except Exception:  # noqa: BLE001
                try:
                    p.kill()
                except Exception:  # noqa: BLE001
                    pass
        try:
            _kill_port(self.internal_port())
        except Exception:  # noqa: BLE001
            pass

    def unload(self) -> bool:
        with self._load_lock:
            was = self.proc is not None
            if was:
                self._terminate()
            self.state = "unloaded"
            vision_busy.clear_busy(self._marker())
            if was:
                print("[Vision] llama-server unloaded (chat LLM reloads lazily, R1)", flush=True)
            return was

    def reap_if_idle(self, now: Optional[float] = None) -> bool:
        secs = float(self.cfg.get("idle_unload_seconds") or 0)
        if secs <= 0 or self.proc is None:
            return False
        now = time.time() if now is None else now
        if now - self.last_used < secs:
            return False
        if not self.infer_slot.acquire(blocking=False):
            return False
        try:
            if self.proc is None or now - self.last_used < secs:
                return False
            self.unload()
            return True
        finally:
            self.infer_slot.release()

    def heartbeat(self) -> None:
        if self.state in ("loading", "loaded"):
            self._mark_busy()

    # ---- inference
    def _chat(self, png: bytes, prompt: str, sampling: Dict[str, Any], max_tokens: int, timeout: float) -> Dict[str, Any]:
        body = {
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
                {"type": "text", "text": prompt}]}],
            "max_tokens": max_tokens, "stream": False, **sampling,
        }
        status, data = _http("POST", self.internal_url() + "/v1/chat/completions", body, timeout)
        if status != 200 or not isinstance(data, dict):
            raise RuntimeError(f"llama-server status {status}")
        text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
        return {"text": text.strip(), "tokens": int((data.get("usage") or {}).get("completion_tokens", 0))}

    def ocr(self, png: bytes, kind: str, lang: Optional[str]) -> Dict[str, Any]:
        self.ensure_loaded()
        c = self.cfg
        prompts = c["prompts"]
        prompt = (prompts.get(lang or c["prompt_lang"]) or prompts[c["prompt_lang"]])[kind]
        max_tokens = int(c["max_tokens"][kind])
        t0 = time.time()
        try:
            for attempt in range(2):
                sampling = dict(c["sampling"])
                if attempt:
                    sampling.update(c["retry_sampling"])
                timeout = float(c["cold_timeout_ms" if self.cold else "timeout_ms"]) / 1000.0
                r = self._chat(png, prompt, sampling, max_tokens, timeout)
                self.cold = False
                self.last_used = time.time()
                if not has_loop(r["text"], c["loop_guard"]):
                    return {"text": r["text"], "tokens": r["tokens"], "ms": int((time.time() - t0) * 1000)}
            return {"text": "", "tokens": 0, "failed": "loop", "ms": int((time.time() - t0) * 1000)}
        except Exception as e:  # noqa: BLE001  stuck/dead model: drop it, caller falls back (D7)
            self.unload()
            raise HTTPException(status_code=504, detail=f"vision inference failed: {type(e).__name__}: {e}")

    def health(self) -> Dict[str, Any]:
        rss = None
        try:
            if self._alive():
                import psutil

                rss = round(psutil.Process(self.proc.pid).memory_info().rss / 2**20, 1)
        except Exception:  # noqa: BLE001
            pass
        state = self.state
        if state == "loaded" and not self._alive():
            state = "unloaded"
        return {
            "status": "ok",
            "state": state,
            "loaded": state == "loaded",
            "model": self.cfg.get("model_name"),
            "idle_unload_seconds": self.cfg.get("idle_unload_seconds"),
            "busy": vision_busy.is_busy(self._marker(), float(self.cfg["busy_marker_stale_seconds"])),
            "rss_mb": rss,
            "error": self.error,
        }


supervisor = Supervisor()


def _reaper(stop: threading.Event) -> None:
    while not stop.wait(REAPER_TICK_S):
        try:
            supervisor.heartbeat()
            supervisor.reap_if_idle()
        except Exception as e:  # noqa: BLE001
            print(f"[Vision Warning] reaper: {e}", flush=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    stop = threading.Event()
    t = threading.Thread(target=_reaper, args=(stop,), name="vision-reaper", daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        supervisor.unload()


app = FastAPI(title="GeoRhizome Vision Service", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health() -> Dict[str, Any]:
    return supervisor.health()


@app.post("/unload")
def unload() -> Dict[str, Any]:
    return {"unloaded": supervisor.unload()}


@app.post("/ocr")
def ocr(req: OcrRequest) -> Dict[str, Any]:
    sup = supervisor
    try:
        raw = base64.b64decode(req.image_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=422, detail="image_b64 is not valid base64")
    size = image_size(raw)
    if size is None:
        raise HTTPException(status_code=422, detail="unreadable image")
    if size[0] * size[1] > int(sup.cfg["max_pixels"]):
        raise HTTPException(status_code=413, detail="image exceeds vision.max_pixels")
    wait_s = float(sup.cfg["overall_timeout_ms"]) / 1000.0
    if not sup.infer_slot.acquire(timeout=wait_s):
        raise HTTPException(status_code=503, detail="vision busy")
    try:
        sup._mark_busy()
        try:
            return sup.ocr(raw, req.kind, req.lang)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=503, detail=f"vision load failed: {e}")
    finally:
        sup.infer_slot.release()


if __name__ == "__main__":
    port = int(supervisor.cfg["port"])
    print(f"Launching Local Vision Server on port {port} (lazy llama-server)", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
