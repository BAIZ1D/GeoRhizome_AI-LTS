"""Static parity tests: installers/install.sh vs install.ps1 (18-02, MAC-01/02/05). No network, no docker."""
from __future__ import annotations

import os
import re
import shutil
import subprocess

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INST = os.path.join(REPO, "installers")


def _read(name: str) -> str:
    with open(os.path.join(INST, name), encoding="utf-8") as f:
        return f.read()


SH = _read("install.sh")
PS1 = _read("install.ps1")


def _block(text: str, start: str, end: str) -> str:
    i = text.index(start)
    j = text.index(end, i + len(start))
    return text[i:j]


def _updater(text: str) -> str:
    return _block(text, "<< 'EOF_UPDATE'", "\nEOF_UPDATE\n")


def test_tessdata_pins_match_ps1():
    base = re.search(r'\$TessdataBase\s*=\s*"([^"]+)"', PS1).group(1)
    hashes = re.findall(r'"(jpn(?:_vert)?\.traineddata)"\s*=\s*"([0-9a-f]{64})"', PS1)
    assert base.endswith("e12c65a915945e4c28e237a9b52bc4a8f39a0cec") and len(hashes) == 2
    assert base in SH
    for name, sha in hashes:
        assert sha in SH, name
    ocr = _block(SH, "# 7b.", "# 8.")
    assert "shasum -a 256" in ocr
    assert "rm -f" in ocr and "SHA256 が一致しません" in ocr


def test_ocr_pip_pins_match_ps1():
    pins = re.search(r"pip install (PyMuPDF==\S+ pymupdf4llm==\S+ pytesseract==\S+)", PS1).group(1)
    assert pins in _block(SH, "# 7b.", "# 8.")


def test_tesseract_langs_checked():
    ocr = _block(SH, "# 7b.", "# 8.")
    assert "--list-langs" in ocr
    assert "^jpn$" in ocr and "^jpn_vert$" in ocr
    assert "TESSDATA_PREFIX" in ocr
    assert "brew install tesseract" in ocr


def test_app_icon():
    desk = _block(SH, "# 11. Desktop shortcuts", "# 12.")
    assert "installers/georhizome.icns" in desk
    for app in ("GeoRhizome AI.app", "Update GeoRhizome AI.app"):
        assert f'{app}/Contents/Resources/applet.icns"' in desk, app
    assert "rm -rf" in desk
    icns = os.path.join(INST, "georhizome.icns")
    assert os.path.isfile(icns) and os.path.getsize(icns) > 0
    with open(icns, "rb") as f:
        assert f.read(4) == b"icns"


def test_compose_refresh_sh():
    main = SH.replace(_updater(SH), "")
    assert re.search(r'cp "\$SOURCE_DIR/installers/georhizome-compose.yml" "\$INSTALL_DIR/docker-compose.yml"', main)
    upd = _updater(SH)
    cp = upd.index('cp "$GR/source/installers/georhizome-compose.yml" "$GR/docker-compose.yml"')
    assert cp < upd.index("docker compose pull")


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash missing")
def test_install_sh_syntax():
    r = subprocess.run(["bash", "-n", os.path.join(INST, "install.sh")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


MAIN_TARBALL = "https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/tarball/main"


def test_source_url_override_defaults_to_main():
    # GR_SOURCE_URL: dev/test seam (tarball URL or local .tar.gz); unset = public main tarball.
    assert f'SRC_URL="${{GR_SOURCE_URL:-{MAIN_TARBALL}}}"' in SH
    assert '"$INSTALL_DIR/source_url"' in SH


def test_updater_follows_recorded_source():
    upd = _updater(SH)
    assert '"$GR/source_url"' in upd
    assert MAIN_TARBALL in upd
    assert "tarball/main \\" not in upd


def test_image_tag_override_writes_compose_override():
    # GR_IMAGE_TAG: dev/test seam; compose auto-loads docker-compose.override.yml, template stays :latest.
    assert '"$INSTALL_DIR/docker-compose.override.yml"' in SH
    assert "ghcr.io/baiz1d/georhizome_ai-lts:${GR_IMAGE_TAG}" in SH
    assert 'rm -f "$INSTALL_DIR/docker-compose.override.yml"' in SH


def test_build_workflow_publishes_branch_tag():
    wf = open(os.path.join(REPO, ".github", "workflows", "docker-build.yml"), encoding="utf-8").read()
    assert "mac/installer-parity" in wf
    assert "type=ref,event=branch" in wf
    assert "value=latest,enable={{is_default_branch}}" in wf


def test_downloads_cannot_hang():
    # A stalled transfer must abort and retry instead of blocking the install forever.
    flags = ("--connect-timeout", "--speed-limit", "--speed-time", "--retry 3", "--retry-all-errors")
    for text in (SH, _updater(SH)):
        for line in (l for l in text.splitlines() if re.search(r"\bcurl\b", l)):
            assert all(f in line for f in flags), line
    assert re.search(r'CURL_DL "\$TESSDATA_BASE/\$TD_NAME" "\$TD_DEST"', SH)
    assert not re.search(r"curl[^\n|]*\|\s*tar", SH)
