#!/usr/bin/env python3
"""TEST ONLY stand-in for llama-server (no model): used to dry-run scripts/ci/vision/run_spike.py locally.

Supports `--help` (flag list) and `--port/--host`; serves GET /health and POST /v1/chat/completions.
Env STUB_DELAY (seconds, default 0.02) simulates latency.
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

if "--help" in sys.argv:
    print("--mmproj --image-min-tokens --image-max-tokens --no-webui -np -t -c --repeat-penalty "
          "--presence-penalty --top-k --jinja --no-mmproj-offload --cache-ram")
    sys.exit(0)


def arg(name: str, default: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


class H(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:  # silence
        pass

    def do_GET(self) -> None:
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self) -> None:
        import time

        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        time.sleep(float(os.environ.get("STUB_DELAY", "0.02")))
        text = "土壌汚染対策法 ノード: 1 開始\nエッジ: 1 -> 1"
        out = {"choices": [{"message": {"content": text}}],
               "usage": {"prompt_tokens": 1024, "completion_tokens": 8},
               "timings": {"prompt_ms": 10.0, "predicted_ms": 5.0}, "n": len(body.get("messages", []))}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    HTTPServer((arg("--host", "127.0.0.1"), int(arg("--port", "8095"))), H).serve_forever()
