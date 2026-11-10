from __future__ import annotations

import json
import os
import threading

import pytest

import hybrid_state as hs


def _j(d, n):
    with open(os.path.join(d, n), encoding="utf-8") as f:
        return json.load(f)


def _set_sparse(d, val):
    p = os.path.join(d, "app_config.json")
    c = _j(d, "app_config.json")
    c["sparse"]["enabled"] = val
    with open(p, "w", encoding="utf-8") as f:
        json.dump(c, f)


def test_enable_and_disable_only_touch_hybrid_enabled(tmp_config_dir):
    before = _j(tmp_config_dir, "app_config.json")
    hs.write_hybrid_enabled(tmp_config_dir, True)
    after = _j(tmp_config_dir, "app_config.json")
    assert after["hybrid"]["enabled"] is True
    exp = json.loads(json.dumps(before))
    exp["hybrid"]["enabled"] = True
    assert after == exp
    hs.write_hybrid_enabled(tmp_config_dir, False)
    exp["hybrid"]["enabled"] = False
    assert _j(tmp_config_dir, "app_config.json") == exp


def test_missing_hybrid_block_raises(tmp_config_dir):
    c = _j(tmp_config_dir, "app_config.json")
    del c["hybrid"]
    with open(os.path.join(tmp_config_dir, "app_config.json"), "w") as f:
        json.dump(c, f)
    with pytest.raises(KeyError, match="hybrid"):
        hs.write_hybrid_enabled(tmp_config_dir, True)


def test_non_bool_coerced(tmp_config_dir):
    r = hs.write_hybrid_enabled(tmp_config_dir, 1)
    assert r["hybrid_enabled"] is True
    assert _j(tmp_config_dir, "app_config.json")["hybrid"]["enabled"] is True
    r = hs.write_hybrid_enabled(tmp_config_dir, "")
    assert r["hybrid_enabled"] is False


@pytest.mark.parametrize("sparse_on", [False, True])
def test_returned_sparse_enabled_matches_disk_and_unchanged(tmp_config_dir, sparse_on):
    _set_sparse(tmp_config_dir, sparse_on)
    r = hs.write_hybrid_enabled(tmp_config_dir, True)
    assert r == {"hybrid_enabled": True, "sparse_enabled": sparse_on}
    assert _j(tmp_config_dir, "app_config.json")["sparse"]["enabled"] is sparse_on
    assert hs.hybrid_effective(tmp_config_dir) is sparse_on


def test_hybrid_effective_requires_both(tmp_config_dir):
    _set_sparse(tmp_config_dir, True)
    hs.write_hybrid_enabled(tmp_config_dir, False)
    assert hs.hybrid_effective(tmp_config_dir) is False
    hs.write_hybrid_enabled(tmp_config_dir, True)
    assert hs.hybrid_effective(tmp_config_dir) is True


def test_other_config_files_untouched(tmp_config_dir):
    names = ("active_models.json", "retrieval.yaml")
    am = os.path.join(tmp_config_dir, "active_models.json")
    if not os.path.exists(am):  # runtime file, untracked in repo
        with open(am, "w", encoding="utf-8") as f:
            json.dump({"sparse": {"enabled": False}}, f)
    before = {n: open(os.path.join(tmp_config_dir, n), "rb").read() for n in names}
    hs.write_hybrid_enabled(tmp_config_dir, True)
    hs.write_hybrid_enabled(tmp_config_dir, False)
    for n in names:
        assert open(os.path.join(tmp_config_dir, n), "rb").read() == before[n]


def test_concurrent_calls_leave_valid_json(tmp_config_dir):
    errs = []

    def w(i):
        try:
            for _ in range(10):
                hs.write_hybrid_enabled(tmp_config_dir, i % 2 == 0)
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=w, args=(i,)) for i in range(16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    assert isinstance(_j(tmp_config_dir, "app_config.json")["hybrid"]["enabled"], bool)
