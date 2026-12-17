from __future__ import annotations

import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "scripts"))

import check_installer_parity as cip  # noqa: E402


def test_installer_parity_checks_all_pass():
    failed = []
    for name, fn in cip.checks():
        try:
            ok = bool(fn())
        except Exception as e:
            ok = False
            name = f"{name} ({e})"
        if not ok:
            failed.append(name)
    assert not failed, failed


def test_installers_need_no_token():
    for path in (cip.SH, cip.PS1):
        text = open(path, encoding="utf-8-sig").read()
        assert not cip._token_hits(text), (path, cip._token_hits(text))
        assert "REPLACE_ME_BEFORE_DISTRIBUTION" not in text


def test_launchers_use_llm_args_and_safe_degrade_trigger():
    for path in (cip.LAUNCH_SH, cip.LAUNCH_BAT):
        text = open(path, encoding="utf-8").read()
        assert "16384" not in text
        assert text.count("llm-args") >= 2  # initial + degrade
        assert "requires flash" in text
        assert not re.search(r"grep\s+-qi\s+['\"]?flash|/c:\"flash\"", text, re.I)
        assert "$HELPER" in text or "%HELPER%" in text
    assert "seq 1 30" in open(cip.LAUNCH_SH, encoding="utf-8").read()
    assert cip._launcher_flash_ok(cip.LAUNCH_SH) and cip._launcher_flash_ok(cip.LAUNCH_BAT)


GOOD_INST = 'pip install "fugashi==1.5.2" "unidic-lite==1.0.8"\npython georhizome_setup.py" download --models-dir x\n'
HEX40 = "a" * 40


def test_sparse_pins_check():
    assert cip.sparse_pins_ok(GOOD_INST)
    assert not cip.sparse_pins_ok(GOOD_INST.replace("fugashi==1.5.2", "fugashi"))
    assert not cip.sparse_pins_ok(GOOD_INST.replace("unidic-lite==1.0.8", "unidic-lite"))
    assert not cip.sparse_pins_ok(GOOD_INST + " --only-binary unidic-lite")
    assert not cip.sparse_pins_ok(GOOD_INST.replace("georhizome_setup", "other"))
    assert not cip.sparse_pins_ok(GOOD_INST + HEX40)
    assert not cip.sparse_pins_ok(GOOD_INST + "SPARSE_BASE_PATH=x")


def test_helper_sparse_check():
    good = 'SPARSE_BASE_PATH = 1\ncfg.get("sparse") ... "revision"\n'
    assert cip.helper_sparse_ok(good)
    assert not cip.helper_sparse_ok(good.replace("SPARSE_BASE_PATH", "X"))
    assert not cip.helper_sparse_ok(good + HEX40)
    assert not cip.helper_sparse_ok(good.replace('"revision"', ""))


def test_revision_equal_check():
    cfg = {"sparse": {"revision": HEX40}}
    assert cip.revision_equal(cfg, {"sparse": [{"revision": HEX40}]})
    assert not cip.revision_equal(cfg, {"sparse": [{"revision": "b" * 40}]})
    assert not cip.revision_equal({"sparse": {}}, {"sparse": [{}]})


def test_stale_scan_ignores_claude_dir(tmp_path):
    stale = cip.STALE[0]
    wt = tmp_path / ".claude" / "worktrees" / "x" / "config"
    wt.mkdir(parents=True)
    (wt / "model_catalog.json").write_text(stale)
    assert cip.scan_stale_hits(str(tmp_path)) == []
    (tmp_path / "other.json").write_text(stale)
    assert len(cip.scan_stale_hits(str(tmp_path))) == 1


# --- Phase 17-01: single compose template, restart "no" (D-01), CI seams, shortcut icon ---

TEMPLATE = os.path.join(cip.INST, "georhizome-compose.yml")
EMPLOYEE = os.path.join(cip.INST, "employee-docker-compose.yml")


def _ps() -> str:
    return open(cip.PS1, encoding="utf-8-sig").read()


def _code(text: str, comment: str = "#") -> str:
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith(comment))


def test_compose_template_restart_no_and_mounts():
    import yaml

    d = yaml.safe_load(open(TEMPLATE, encoding="utf-8"))
    core = d["services"]["georhizome-core"]
    assert core["restart"] == "no"
    assert "./storage:/app/server/storage" in core["volumes"]
    env = core["environment"]
    assert "STORAGE_DIR=/app/server/storage" in env
    urls = [e for e in env if re.match(r"^[A-Z_]*(_BASE_PATH|HARDWARE_SERVER_URL)=", e)]
    assert urls
    for e in urls:
        assert "host.docker.internal" in e and "127.0.0.1" not in e and "localhost" not in e, e
    assert 'restart: "no"' in open(TEMPLATE, encoding="utf-8").read()


def test_no_unless_stopped_in_installers():
    hits = []
    for fn in os.listdir(cip.INST):
        p = os.path.join(cip.INST, fn)
        if os.path.isfile(p) and not fn.endswith((".ico", ".pyc")):
            if "unless-stopped" in _code(open(p, encoding="utf-8-sig", errors="ignore").read()):
                hits.append(fn)
    assert not hits, hits


def test_installers_copy_single_template():
    ps, sh = _ps(), open(cip.SH, encoding="utf-8").read()
    assert "image: ghcr.io" not in ps and "image: ghcr.io" not in sh
    assert "georhizome-compose.yml" in ps and "georhizome-compose.yml" in sh
    assert open(EMPLOYEE, "rb").read() == open(TEMPLATE, "rb").read()


def _block(ps: str, start: str, end: str) -> str:
    i = ps.index(start)
    return ps[i:ps.index(end, i)]


def _guard_lines(ps: str):
    return [l for l in ps.splitlines() if re.match(r"\s*if\s*\(\s*-not\s+\$(CI|Unattended|SkipImagePull)\b", l) or "$env:GR_" in l and l.strip().startswith("if")]


def test_docker_check_and_shortcuts_unconditional():
    ps = _ps()
    docker = _block(ps, "# 1. Check Docker", "# 2.")
    shortcuts = _block(ps, "# 11. Desktop shortcuts", "# 12.")
    for blk in (docker, shortcuts):
        assert not re.search(r"if\s*\(\s*-not\s+\$CI\b", blk), blk
        assert "GR_" not in blk
    assert 'Get-Command "docker"' in docker


def test_unattended_and_skip_pull_seams():
    ps = _ps()
    assert re.search(r"\$Unattended\s*=\s*\(\$env:GR_UNATTENDED -eq '1'\)\s*-or\s*\$CI", ps)
    assert re.search(r"\$SkipImagePull\s*=\s*\(\$env:GR_SKIP_IMAGE_PULL -eq '1'\)\s*-or\s*\$CI", ps)
    lines = ps.splitlines()
    for i, l in enumerate(lines):
        if "ReadKey" in l:
            ctx = "\n".join(lines[max(0, i - 3):i])
            assert re.search(r"if\s*\(\s*-not\s+\$Unattended\s*\)", ctx), (i, l)
    pull = [i for i, l in enumerate(lines) if "docker compose pull" in l and "Invoke-Native" in l]
    assert pull
    for i in pull:
        assert re.search(r"if\s*\(\s*-not\s+\$SkipImagePull\s*\)", "\n".join(lines[max(0, i - 2):i + 1]))


def test_shortcut_icon_and_japanese_description():
    shortcuts = _block(_ps(), "# 11. Desktop shortcuts", "# 12.")
    assert shortcuts.count('IconLocation = "$INSTALL_DIR\\georhizome.ico,0"') == 2
    descs = re.findall(r"\.Description\s*=\s*\"([^\"]+)\"", shortcuts)
    assert len(descs) == 2
    assert all(re.search(r"[぀-ヿ一-鿿]", d) for d in descs)
    assert "georhizome.ico" in _ps().split("# 11. Desktop shortcuts")[0] or "georhizome.ico" in shortcuts
    assert os.path.getsize(os.path.join(cip.INST, "georhizome.ico")) > 0


ZIPBALL = "https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/zipball/main"


def test_update_zip_url_seam_and_compose_refresh():
    ps = _ps()
    upd = ps[ps.index("$UpdatePs1 = @'"):]
    upd = upd[:upd.index("\n'@")]
    get_src = _block(ps, "function Get-Source", "\n}\n")
    for blk in (upd, get_src):
        assert "$env:GR_UPDATE_ZIP_URL" in blk
        assert ZIPBALL in blk
    refresh = upd.find("georhizome-compose.yml")
    assert refresh >= 0
    # compose template copied over %GR%\docker-compose.yml before the pull
    assert re.search(r"georhizome-compose\.yml[^\n]*docker-compose\.yml", upd)
    assert refresh < upd.index("docker compose pull")


# ── 18-04: mac parity checks must bite on drift ─────────────────────────────
def _txt(path):
    return open(path, encoding="utf-8-sig").read()


def test_tessdata_pins_extracted_and_equal():
    sh, ps = _txt(cip.SH), _txt(cip.PS1)
    pins = cip.tessdata_pins(ps)
    assert len(pins) == 3 and any("e12c65a" in p for p in pins)
    assert cip.tessdata_pins(sh) == pins
    mutated = sh.replace("36bdf9ac823f5911", "36bdf9ac823f5912")
    assert cip.tessdata_pins(mutated) != pins


def test_ocr_pins_extracted_and_equal():
    sh, ps = _txt(cip.SH), _txt(cip.PS1)
    assert cip.ocr_pins(ps) == {"PyMuPDF==2.2", "pymupdf4llm==2.2", "pytesseract==0.3.13"}
    assert cip.ocr_pins(sh) == cip.ocr_pins(ps)
    assert cip.ocr_pins(sh.replace("pytesseract==0.3.13", "pytesseract==0.3.10")) != cip.ocr_pins(ps)


def test_mac_launcher_ok_bites():
    t = _txt(cip.LAUNCH_SH)
    assert cip.mac_launcher_ok(t)
    assert not cip.mac_launcher_ok(re.sub(r"trap 'cleanup; exit 0' HUP TERM INT", "trap 'cleanup; exit 0' TERM INT", t))
    assert not cip.mac_launcher_ok(t.replace('--pid $$', ''))
    assert not cip.mac_launcher_ok(t.replace("shutdown.done", "shutdown.txt"))
    assert not cip.mac_launcher_ok(t + "\npkill -f llama_cpp.server\n")


def _t(path):
    return open(path, encoding="utf-8").read()


def test_vision_installers_check_positive_and_negative():
    sh, ps, helper = _t(cip.SH), _t(cip.PS1), _t(cip.HELPER)
    assert cip.vision_installers_ok(sh, ps, helper)
    assert not cip.vision_installers_ok(sh.replace("GITHUB_ACTIONS", "X"), ps, helper)
    assert not cip.vision_installers_ok(sh, ps.replace("GITHUB_ACTIONS", "X"), helper)
    assert not cip.vision_installers_ok(sh, ps, helper.replace("GITHUB_ACTIONS", "X"))
    assert not cip.vision_installers_ok(sh, ps.replace("Get-AuthenticodeSignature", "Nope"), helper)
    assert not cip.vision_installers_ok(sh, ps.replace("$VisionRuntimeFns + ", ""), helper)


def test_curl_dl_check():
    sh = _t(cip.SH)
    assert cip.curl_dl_ok(sh)
    assert sh.count("CURL_DL") >= 2
    assert not cip.curl_dl_ok(sh.replace("--retry 3", "--retry 0"))
    assert not cip.curl_dl_ok(sh + "\ncurl -fsSL https://x | tar -xz\n")


def test_launchers_start_vision_and_kill_8005():
    sh, bat = _t(cip.LAUNCH_SH), _t(cip.LAUNCH_BAT)
    assert cip.launchers_vision_ok(sh, bat)
    assert "local_vision_server.py" in sh and "local_vision_server.py" in bat
    assert not cip.launchers_vision_ok(sh, bat.replace("8004 8005", "8004"))
    assert not cip.launchers_vision_ok(sh.replace("local_vision_server", "x"), bat)


def test_helper_vision_check():
    helper = _t(cip.HELPER)
    assert cip.helper_vision_ok(helper)
    assert not cip.helper_vision_ok(helper.replace("8000, 8001, 8002, 8003, 8004, 8005", "8000, 8001, 8002, 8003, 8004"))
    assert not cip.helper_vision_ok(helper + "\nAuthorization = 1\n")


def test_no_tokens_anywhere_in_installers():
    for name in os.listdir(os.path.join(REPO, "installers")):
        p = os.path.join(REPO, "installers", name)
        if os.path.isfile(p) and name.endswith((".py", ".sh", ".ps1", ".bat", ".command")):
            text = open(p, encoding="utf-8-sig").read()
            assert "GHCR_READ_TOKEN" not in text and "docker login" not in text, name


def test_launchers_single_instance_and_startup_teardown_order():
    sh, bat = _t(cip.LAUNCH_SH), _t(cip.LAUNCH_BAT)
    assert cip.launchers_single_instance_ok(sh, bat)
    # cleanup after the first service / without the call fails the check
    assert not cip.launchers_single_instance_ok(sh.replace("startup-cleanup", "x-cleanup"), bat)
    assert not cip.launchers_single_instance_ok(sh, bat.replace("startup-cleanup", "x-cleanup"))
    assert cip.helper_single_instance_ok(_t(cip.HELPER))
    assert not cip.helper_single_instance_ok(_t(cip.HELPER).replace("VISION_CHILD_PORT = 8105", ""))
