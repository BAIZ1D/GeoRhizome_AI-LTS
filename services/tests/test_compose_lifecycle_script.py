"""Static guards for the Linux compose lifecycle CI script (17-05)."""
from __future__ import annotations

import os
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "run_compose_lifecycle.sh"
OVERRIDE = REPO / "scripts" / "ci" / "compose-ci-override.yml"
WF = REPO / ".github" / "workflows" / "docker-core-verify.yml"


def _code() -> str:
    return "\n".join(l for l in SCRIPT.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("#"))


def _idx(text: str, pat: str, start: int = 0) -> int:
    m = re.compile(pat).search(text, start)
    assert m, pat
    return m.start()


def test_uses_shipped_template_unmodified():
    t = _code()
    assert "installers/georhizome-compose.yml" in t
    assert re.search(r"cmp\b[^\n]*georhizome-compose\.yml", t)
    assert "compose-ci-override.yml" in t
    assert "set -euo pipefail" in t


def test_lifecycle_order():
    t = _code()
    up1 = _idx(t, r"\bup -d\b")
    e2e = _idx(t, r"e2e_japanese\.mjs", up1)
    seed = _idx(t, r"persistence_check\.mjs[^\n]*--phase seed", e2e)
    mtime = _idx(t, r"stat -c %Y", seed)
    down = _idx(t, r"\bdown\b", mtime)
    up2 = _idx(t, r"\bup -d\b", down)
    verify = _idx(t, r"persistence_check\.mjs[^\n]*--phase verify", up2)
    restart = _idx(t, r"RestartPolicy", up2)
    assert up1 < e2e < seed < mtime < down < up2 < verify
    assert restart > up2 and re.search(r'RestartPolicy[^\n]*\n?[^\n]*"no"', t)
    assert "anythingllm.db" in t


def test_only_override_has_loopback():
    o = OVERRIDE.read_text(encoding="utf-8")
    assert "host.docker.internal:127.0.0.1" in o and "network_mode: host" in o and "D-15" in o
    assert "127.0.0.1" not in (REPO / "installers" / "georhizome-compose.yml").read_text(encoding="utf-8")
    hits = []
    for p in (REPO / "installers").iterdir():
        if p.suffix in {".yml", ".yaml"} and "127.0.0.1" in p.read_text(encoding="utf-8"):
            hits.append(p.name)
    assert not hits, hits


def test_workflow_runs_lifecycle_after_container_e2e():
    import yaml

    wf = yaml.safe_load(WF.read_text(encoding="utf-8"))
    steps = wf["jobs"]["build-and-run"]["steps"]
    blob = [str(s.get("run", "")) + " " + str(s.get("env", "")) for s in steps]
    i_run = next(i for i, b in enumerate(blob) if "run_core_container.sh" in b)
    assert "GR_COMPOSE_LIFECYCLE" in blob[i_run]
    assert any("compose-lifecycle" in str(s.get("with", {}).get("path", "")) for s in steps[i_run:])
    core = (REPO / "scripts" / "ci" / "run_core_container.sh").read_text(encoding="utf-8")
    e2e = core.index("e2e_japanese.mjs")
    assert core.index("run_compose_lifecycle.sh") > e2e
