"""Static tests: install.ps1 branch seams for testing a branch on a real laptop (source + image tag)."""
from __future__ import annotations

import os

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
