"""Static tests: install.ps1 branch seams for testing a branch on a real laptop (source + image tag)."""
from __future__ import annotations

import os
import re

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PS1 = open(os.path.join(REPO, "installers", "install.ps1"), encoding="utf-8").read()
WF = open(os.path.join(REPO, ".github", "workflows", "docker-build.yml"), encoding="utf-8").read()
MAIN_ZIP = "https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/zipball/main"


def _updater() -> str:
    i = PS1.index("$UpdatePs1 = @'")
    return PS1[i:PS1.index("'@", i)]


def test_installer_records_source_for_updater():
    assert '"$INSTALL_DIR\\source_url"' in PS1


def test_updater_follows_recorded_source_then_main():
    upd = _updater()
    assert '"$GR\\source_url"' in upd
    assert MAIN_ZIP in upd


def test_image_tag_override_written_or_removed():
    assert '"$INSTALL_DIR\\docker-compose.override.yml"' in PS1
    assert "ghcr.io/baiz1d/georhizome_ai-lts:$($env:GR_IMAGE_TAG)" in PS1
    assert 'Remove-Item "$INSTALL_DIR\\docker-compose.override.yml"' in PS1


def test_build_workflow_publishes_windows_branch_tag():
    assert "ci/windows-e2e" in WF
    assert "type=ref,event=branch" in WF
    assert "value=latest,enable={{is_default_branch}}" in WF


def test_windows_downloads_are_time_boxed_and_retried():
    # A stalled download must abort and retry instead of blocking the install forever.
    ps1 = PS1
    assert "function Save-Download" in ps1
    for line in (l for l in ps1.splitlines() if re.search(r"Invoke-(WebRequest|RestMethod)", l)):
        assert "-TimeoutSec" in line, line
    assert "Save-Download $TesseractExeUrl $TessInstaller" in ps1
    assert 'Save-Download "$TessdataBase/$Name" $Dest' in ps1
    assert "Save-Download $ZipUrl $Zip" in ps1
