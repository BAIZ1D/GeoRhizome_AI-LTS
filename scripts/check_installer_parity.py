#!/usr/bin/env python3
"""Static parity checks for the macOS (install.sh) and Windows (install.ps1) installers.

Usage: python scripts/check_installer_parity.py   (exit 1 on any failure)
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Callable, List, Tuple

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INST = os.path.join(REPO, "installers")
SH = os.path.join(INST, "install.sh")
PS1 = os.path.join(INST, "install.ps1")
LAUNCH_SH = os.path.join(INST, "start_georhizome.command")
LAUNCH_BAT = os.path.join(INST, "start_georhizome.bat")
HELPER = os.path.join(INST, "georhizome_setup.py")
COMPOSE_TEMPLATE = os.path.join(INST, "georhizome-compose.yml")
EMPLOYEE_COMPOSE = os.path.join(INST, "employee-docker-compose.yml")

# Built by concatenation so this file does not itself match the stale-name scan.
STALE = ["Qwen3.5" + "-0.8B", "Takenoko" + "12345678"]
HF_LEGACY_CLI = "huggingface" + "-cli"
EXPECTED_DEFAULTS = {
    "embedding": "cl-nagoya/ruri-v3-310m",
    "reranker": "cl-nagoya/ruri-v3-reranker-310m",
    "llm_repo": "webbigdata/Qwen3-0.6B_WBD",
    "llm_file": "Q8_0-00001-of-00002.gguf",
}
PINS = [
    "torch==2.5.1",
    "transformers==5.18.0",
    "sentence-transformers==6.1.0",
    "huggingface_hub>=1.31,<2",
    "llama-cpp-python[server]==0.3.19",
    "requests",
    "fugashi==1.5.2",
    "unidic-lite==1.0.8",
]
HEX40_RE = re.compile(r"\b[0-9a-f]{40}\b")
SCAN_SKIP_DIRS = {".git", "node_modules", ".planning", "graphify-out", "__pycache__", ".venv", "data", "dist", ".claude"}
SCAN_SKIP_FILES = {
    os.path.join(REPO, "config", "model_catalog.json"),
    os.path.join(REPO, "CLAUDE.md"),
    os.path.join(REPO, "config", "active_models.json"),  # gitignored live runtime state
    # third-party Hugging Face model listings, not project config
    os.path.join(REPO, "services", "hwfit", "data", "hf_models.json"),
    os.path.join(REPO, "services", "hwfit", "data", "mlx_community_models.json"),
}
SCAN_EXT = {".py", ".js", ".jsx", ".mjs", ".json", ".sh", ".ps1", ".bat", ".command", ".yml", ".yaml", ".env", ".example", ".md"}


def _read(p: str) -> str:
    with open(p, encoding="utf-8") as f:
        return f.read()


def _compose_blocks() -> List[Tuple[str, str]]:
    sh = _read(SH)
    ps = _read(PS1)
    out: List[Tuple[str, str]] = []
    m = re.search(r"<< 'EOF_COMPOSE'[^\n]*\n(.*?)\nEOF_COMPOSE", sh, re.S)
    if m:
        out.append(("install.sh", m.group(1)))
    m = re.search(r"\$ComposeContent = @(['\"])\r?\n(.*?)\r?\n\1@", ps, re.S)
    if m:
        body = m.group(2)
        out.append(("install.ps1", body if m.group(1) == "'" else body.replace("`$", "$")))
    return out


def compose_single_source() -> bool:
    """One shipped compose template: installers copy it, no inline compose text (17-01)."""
    if not os.path.isfile(COMPOSE_TEMPLATE):
        return False
    sh, ps = _read(SH), _read(PS1)
    copies = "georhizome-compose.yml" in sh and "georhizome-compose.yml" in ps
    inline = "image: ghcr.io" in sh or "image: ghcr.io" in ps
    with open(COMPOSE_TEMPLATE, "rb") as a, open(EMPLOYEE_COMPOSE, "rb") as b:
        same = a.read() == b.read()
    return copies and not inline and same


def compose_restart_no() -> bool:
    """D-01: the container runs only while the launcher runs."""
    import yaml

    if not os.path.isfile(COMPOSE_TEMPLATE):
        return False
    d = yaml.safe_load(_read(COMPOSE_TEMPLATE))
    return d["services"]["georhizome-core"].get("restart") == "no"


def _helper_defaults() -> dict:
    sys.path.insert(0, INST)
    import georhizome_setup  # noqa: E402

    return georhizome_setup.default_artifacts(os.path.join(REPO, "config"))


def _token_hits(text: str) -> list:
    """Installers must need no token: public GHCR image and public GitHub repo."""
    pats = [r"GHCR_READ_TOKEN", r"docker\s+login", r"ghp_", r"Authorization\s*[:=]\s*\"?(token|Bearer)", r"\$Token\b"]
    return [p for p in pats if re.search(p, text, re.IGNORECASE)]


def _launcher_flash_ok(path: str) -> bool:
    t = _read(path)
    bare = re.search(r"grep\s+-qi\s+['\"]?flash|/c:\"flash\"", t, re.I)
    return "llm-args" in t and "16384" not in t and "requires flash" in t and not bare


def sparse_pins_ok(text: str) -> bool:
    """Installer carries fugashi/unidic-lite pins (sdist, no --only-binary on them), invokes the
    helper download, and carries neither a 40-hex revision nor SPARSE_BASE_PATH (W1)."""
    pins = "fugashi==1.5.2" in text and "unidic-lite==1.0.8" in text
    no_binary = not [l for l in text.splitlines() if "only-binary" in l and ("fugashi" in l or "unidic" in l)]
    helper = re.search(r"georhizome_setup\.py\"?\s+download", text) is not None
    # The pinned tessdata_best commit (native OCR, plan 16-07) is a legitimate 40-hex literal, not an HF revision.
    scan = "\n".join(l for l in text.splitlines() if "tessdata_best" not in l)
    return pins and no_binary and helper and not HEX40_RE.search(scan) and "SPARSE_BASE_PATH" not in text


def helper_sparse_ok(text: str) -> bool:
    return "SPARSE_BASE_PATH" in text and '"sparse"' in text and '"revision"' in text and not HEX40_RE.search(text)


def revision_equal(cfg: dict, cat: dict) -> bool:
    rev = (cfg.get("sparse") or {}).get("revision")
    items = cat.get("sparse") or [{}]
    return bool(rev) and rev == items[0].get("revision")


def scan_stale_hits(root: str = REPO) -> List[str]:
    hits = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SCAN_SKIP_DIRS and os.path.join(cur, d) != os.path.join(root, "ex")]
        for fn in files:
            p = os.path.join(cur, fn)
            if p in SCAN_SKIP_FILES or os.path.splitext(fn)[1] not in SCAN_EXT and fn != ".env":
                continue
            if p == os.path.abspath(__file__) or fn == "test_installer_parity.py":
                continue
            try:
                txt = _read(p)
            except Exception:
                continue
            for s in STALE + [HF_LEGACY_CLI]:
                if s in txt:
                    hits.append(f"{os.path.relpath(p, root)}: {s}")
    return hits


def tessdata_pins(text: str) -> set:
    """Pinned tessdata_best base (commit e12c65a...) + the 64-hex SHA256s next to *.traineddata."""
    pins = set(re.findall(r"https://raw\.githubusercontent\.com/tesseract-ocr/tessdata_best/[0-9a-f]{40}", text))
    for line in text.splitlines():
        if "traineddata" in line:
            pins.update(re.findall(r"\b[0-9a-f]{64}\b", line))
    return pins


def ocr_pins(text: str) -> set:
    return set(re.findall(r"\b(?:PyMuPDF|pymupdf4llm|pytesseract)==[\w.]+", text))


def mac_launcher_ok(text: str) -> bool:
    """trap covering HUP+TERM+INT, spawn-watchdog bound to $$, shutdown.done written, no pkill -f."""
    trap = any(re.match(r"\s*trap\s+'[^']*cleanup", l) and all(re.search(rf"\b{s}\b", l) for s in ("HUP", "TERM", "INT"))
               for l in text.splitlines())
    return (trap and 'spawn-watchdog --gr "$GR" --pid $$' in text and "shutdown.done" in text
            and "pkill -f" not in text)


def checks() -> List[Tuple[str, Callable[[], bool]]]:
    sh, ps = _read(SH), _read(PS1)
    both = {"install.sh": sh, "install.ps1": ps}

    def stale_scan() -> bool:
        hits = scan_stale_hits()
        if hits:
            print("    " + "\n    ".join(hits[:20]))
        return not hits

    def defaults_same() -> bool:
        ok = all(re.search(r"georhizome_setup\.py\"?\s+download", t) for t in both.values())
        got = _helper_defaults()
        return ok and {k: got.get(k) for k in EXPECTED_DEFAULTS} == EXPECTED_DEFAULTS

    def no_other_models() -> bool:
        return all(not re.search(r"[\w.-]+\.gguf", t) for t in both.values())

    def compose_valid() -> bool:
        import yaml

        blocks = _compose_blocks()
        if os.path.isfile(COMPOSE_TEMPLATE):
            blocks.append(("georhizome-compose.yml", _read(COMPOSE_TEMPLATE)))
        if not blocks:
            return False
        for _, b in blocks:
            d = yaml.safe_load(b)
            env = d["services"]["georhizome-core"]["environment"]
            if not isinstance(env, list) or not all(isinstance(e, str) and re.match(r"^[A-Z_]+=\S*$", e) for e in env):
                return False
            if not any(e.startswith("HARDWARE_SERVER_URL=") for e in env):
                return False
        return True

    return [
        ("both installers download the same three defaults via the helper", defaults_same),
        ("no hardcoded GGUF names in installers", no_other_models),
        ("no stale default names / legacy hf CLI outside catalog data", stale_scan),
        ("macOS uses GGML_METAL (not LLAMA_METAL)", lambda: 'CMAKE_ARGS="-DGGML_METAL=on"' in sh and "LLAMA_METAL" not in sh),
        ("Python >=3.10 check in both", lambda: all(re.search(r"\(3,\s*10\)", t) for t in both.values())),
        ("no token handling (public image/repo)", lambda: all(not _token_hits(t) for t in both.values())),
        ("pinned set in both", lambda: all(p in t for p in PINS for t in both.values())),
        ("no unpinned hub upgrade", lambda: all(not re.search(r"pip install -U huggingface_hub", t) for t in both.values())),
        ("install.sh: no /dev/null on pip/download lines", lambda: not [l for l in sh.splitlines() if re.search(r"pip|georhizome_setup|curl", l) and "/dev/null" in l and "command -v" not in l]),
        ("install.ps1: no Out-Null on pip/download lines", lambda: not [l for l in ps.splitlines() if re.search(r"pip|georhizome_setup|Invoke-RestMethod", l) and "Out-Null" in l]),
        ("install.ps1 checks $LASTEXITCODE", lambda: "$LASTEXITCODE" in ps),
        ("install.ps1 writes UTF-8 without BOM", lambda: "UTF8Encoding]::new($false)" in ps and "Out-File" not in ps),
        ("compose YAML blocks parse", compose_valid),
        ("launchers read LLM from config via helper", lambda: all("llm-path" in _read(p) and ".gguf" not in _read(p) for p in (LAUNCH_SH, LAUNCH_BAT))),
        ("launchers use llm-args, no 16384, degrade only on 'requires flash'", lambda: all(_launcher_flash_ok(p) for p in (LAUNCH_SH, LAUNCH_BAT))),
        ("sparse pins + helper download, no revision/env literal in installers", lambda: all(sparse_pins_ok(t) for t in both.values())),
        ("helper has SPARSE_BASE_PATH and config-driven revision (no 40-hex)", lambda: helper_sparse_ok(_read(HELPER))),
        ("config sparse.revision == catalog sparse[0].revision", lambda: revision_equal(
            json.loads(_read(os.path.join(REPO, "config", "app_config.json"))),
            json.loads(_read(os.path.join(REPO, "config", "model_catalog.json"))))),
        ("OTA updaters download models before migrate", lambda: _ota_download_first(sh, ps)),
        ("vision/VC++ steps optional, CI-skipped, shared by installer and updater", lambda: vision_installers_ok(sh, ps, _read(HELPER))),
        ("install.sh CURL_DL time-boxed retry helper", lambda: curl_dl_ok(sh)),
        ("launchers start vision supervisor and kill 8005", lambda: launchers_vision_ok(_read(LAUNCH_SH), _read(LAUNCH_BAT))),
        ("launchers: single instance + startup teardown before flags/watchdog/services", lambda: launchers_single_instance_ok(_read(LAUNCH_SH), _read(LAUNCH_BAT))),
        ("helper: stop previous launcher+watchdog, then flags, then stale listeners (8105 too)", lambda: helper_single_instance_ok(_read(HELPER))),
        ("helper: VISION_BASE_PATH, WATCHDOG_PORTS has 8005, no tokens", lambda: helper_vision_ok(_read(HELPER))),
        ("OTA updaters migrate .env", lambda: all("georhizome_setup.py" in t and " migrate" in t for t in both.values())),
        ("compose template single source", compose_single_source),
        ("compose restart no (D-01)", compose_restart_no),
        ("tessdata pins identical sh/ps1", lambda: len(tessdata_pins(ps)) == 3 and tessdata_pins(sh) == tessdata_pins(ps)),
        ("OCR pip pins identical sh/ps1", lambda: len(ocr_pins(ps)) == 3 and ocr_pins(sh) == ocr_pins(ps)),
        ("mac launcher: trap HUP+TERM+INT, spawn-watchdog --pid $$, shutdown.done, no pkill -f",
         lambda: mac_launcher_ok(_read(LAUNCH_SH))),
        ("nested georhizome-ai-source/services removed", lambda: not os.path.exists(os.path.join(REPO, "georhizome-ai-source", "services"))),
    ]


def vision_installers_ok(sh: str, ps: str, helper: str) -> bool:
    """Phase 21 (D4/D17, R3): vision/VC++ provisioning is optional, CI-skipped and token-free."""
    ok = all("GITHUB_ACTIONS" in t for t in (sh, ps, helper))  # CI skip in every layer
    ok = ok and "GEORHIZOME_SKIP_VISION" in helper and "download_vision" in helper
    ok = ok and "[WARN]" in helper and "def download_vision" in helper
    ok = ok and "vc_redist" in ps and "Get-AuthenticodeSignature" in ps and "Install-VcRuntime" in ps
    # the OTA updater block reuses the same runtime functions and runs the same download step
    j = ps.find("$UpdatePs1 = @'")
    upd = ps[j:ps.find("\n'@", j)] if j >= 0 else ""
    ok = ok and "Install-VcRuntime" in upd and "$VisionRuntimeFns + " in ps
    return ok


def curl_dl_ok(sh: str) -> bool:
    """install.sh: time-boxed CURL_DL (defined, used for the tarball in installer and updater), no piped retries."""
    i = sh.find("update_georhizome")
    return (
        "CURL_DL()" in sh
        and sh.count("CURL_DL ") >= 2
        and "--max-time" in sh and "--retry 3" in sh
        and i >= 0 and "CURL_DL" in sh[i:]
        and not re.search(r"curl[^\n]*\|\s*tar", sh)
    )


def launchers_vision_ok(sh_launcher: str, bat_launcher: str) -> bool:
    """Both launchers start the lazy vision supervisor and tear down port 8005 (B2)."""
    m = re.search(r"for %%P in \(([^)]*)\) do call :kill_port", bat_launcher)
    ports = m.group(1).split() if m else []
    return (
        "local_vision_server" in sh_launcher and "local_vision_server" in bat_launcher
        and "8005" in ports and "8005" in sh_launcher
    )


def launchers_single_instance_ok(sh_launcher: str, bat_launcher: str) -> bool:
    """Both launchers run `startup-cleanup` (single instance, then stale-listener kill) right after cd GR:
    before the stale-flag removal, the watchdog spawn, write-env and the first service."""
    def ordered(txt: str, cd_pat: str) -> bool:
        cd = re.search(cd_pat, txt)
        su = txt.find("startup-cleanup")
        if not cd or su < cd.end():
            return False
        later = [txt.find(x) for x in ("shutdown.done", "spawn-watchdog", "write-env", "local_bge_server")]
        return all(i < 0 or i > su for i in later)

    return (
        ordered(sh_launcher, r'cd "\$GR"')
        and ordered(bat_launcher, r'(?i)cd /d "%GR%"')
    )


def helper_single_instance_ok(helper: str) -> bool:
    """Helper owns the ordering: stop previous launcher+watchdog, then flags, then 8000-8005 + 8105 listeners."""
    i = helper.find("def startup_cleanup")
    body = helper[i:helper.find("\ndef main", i)] if i >= 0 else ""
    order = [body.find(x) for x in ("stop_fn(gr)", "_rm(gr, SHUTDOWN_DONE, STOP_FLAG)", "teardown_fn(")]
    return (
        "def stop_previous" in helper and "VISION_CHILD_PORT = 8105" in helper
        and "STARTUP_PORTS" in body and "llama-server.*--mmproj" in body
        and all(x >= 0 for x in order) and order == sorted(order)
        and "前回の GeoRhizome AI を終了しています" in helper
    )


def helper_vision_ok(helper: str) -> bool:
    return (
        "VISION_BASE_PATH" in helper
        and re.search(r"WATCHDOG_PORTS[^=\n]*=\s*\([^)]*8005", helper) is not None
        and not re.search(r"Authorization|GHCR_READ_TOKEN|docker login", helper)
    )


def _ota_download_first(sh: str, ps: str) -> bool:
    i = sh.find("update_georhizome")
    j = ps.find("$UpdatePs1 = @'")
    blocks = [sh[i:] if i >= 0 else "", ps[j:ps.find("\n'@", j)] if j >= 0 else ""]
    for b in blocks:
        d, m = b.find("georhizome_setup.py\" download"), b.find("georhizome_setup.py\" migrate")
        if d < 0 or m < 0 or d > m:
            return False
    return True


def main() -> int:
    failed = 0
    for name, fn in checks():
        try:
            ok = bool(fn())
        except Exception as e:  # report, don't crash
            print(f"    error: {e}")
            ok = False
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
        failed += 0 if ok else 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
