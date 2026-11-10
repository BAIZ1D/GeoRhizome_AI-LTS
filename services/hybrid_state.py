"""Single locked, atomic writer of ``hybrid.enabled`` in app_config.json.

Only ``hybrid.enabled`` is ever mutated. ``sparse.enabled`` gates hybrid at
runtime, so the writer reports it (read-only) and ``hybrid_effective`` returns
true only when both flags are on.

A default-on decision must additionally call
``sparse_state.sync_sparse_state(config_dir, True)`` so active_models.json stays
consistent (D-06; done by plan 15-07, not here).
"""

from __future__ import annotations

import os
from typing import Dict

from core.config_io import CONFIG_LOCK, atomic_write_json, read_json

APP = "app_config.json"


def write_hybrid_enabled(config_dir: str, enabled: bool) -> Dict[str, bool]:
    """Set app_config.json hybrid.enabled atomically under CONFIG_LOCK.

    Returns {"hybrid_enabled": bool, "sparse_enabled": bool}; sparse is only read."""
    with CONFIG_LOCK:
        cp = os.path.join(config_dir, APP)
        app = read_json(cp)
        hybrid = app.get("hybrid")
        if not isinstance(hybrid, dict):
            raise KeyError("app_config.json: missing 'hybrid' block")
        hybrid["enabled"] = bool(enabled)
        atomic_write_json(cp, app)
        sparse = app.get("sparse")
        sparse_on = bool(sparse.get("enabled")) if isinstance(sparse, dict) else False
        return {"hybrid_enabled": hybrid["enabled"], "sparse_enabled": sparse_on}


def hybrid_effective(config_dir: str) -> bool:
    """True only if both hybrid.enabled and sparse.enabled are true."""
    with CONFIG_LOCK:
        app = read_json(os.path.join(config_dir, APP))
    hybrid = app.get("hybrid")
    sparse = app.get("sparse")
    return bool(
        isinstance(hybrid, dict)
        and isinstance(sparse, dict)
        and hybrid.get("enabled") is True
        and sparse.get("enabled") is True
    )
