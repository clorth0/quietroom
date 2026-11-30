"""[[allow]] / [[block]] lists load from validated config; bad entries fail loudly."""
from __future__ import annotations

import copy

import pytest

from quietroom.config import ConfigError, NodeConfig, config_warnings


def doc(**sections):
    base = {
        "node": {"id": "n1", "poll_s": 1.0},
        "segments": [{"name": "uhf", "start_hz": 300_000_000, "stop_hz": 470_000_000}],
        "store": {"path": "/tmp/q.db"},
        "alerts": {"min_score": 80, "cooldown_s": 3600},
    }
    out = copy.deepcopy(base)
    out.update(sections)
    return out


def errors(d):
    with pytest.raises(ConfigError) as ei:
        NodeConfig.from_dict(d)
    return ei.value.issues, str(ei.value)


def test_missing_allow_and_block_is_an_empty_policy():
    cfg = NodeConfig.from_dict(doc())
    assert cfg.policy.allow == [] and cfg.policy.block == []


def test_allow_and_block_lists_load_from_config():
    cfg = NodeConfig.from_dict(
        doc(
            allow=[{"start": "315M", "stop": "316M", "label": "garage", "segment": "uhf"}],
            block=[{"start_hz": 308_000_000, "stop_hz": 309_000_000, "label": "bug"}],
        )
    )
    assert len(cfg.policy.allow) == 1 and len(cfg.policy.block) == 1
    a = cfg.policy.allow[0]
    assert (a.start_hz, a.stop_hz) == (315_000_000, 316_000_000)
    assert a.label == "garage" and a.segment == "uhf"
    b = cfg.policy.block[0]
    assert (b.start_hz, b.stop_hz) == (308_000_000, 309_000_000)
    assert b.label == "bug" and b.segment is None


def test_unknown_section_allows_suggests_allow():
    _issues, msg = errors(doc(allows=[{"start": "315M", "stop": "316M"}]))
    assert "unknown key 'allows'" in msg or 'unknown key "allows"' in msg
    assert "allow" in msg


def test_allow_must_be_an_array_of_tables():
    _issues, msg = errors(doc(allow={"start": "315M", "stop": "316M"}))
    assert "[[allow]]" in msg


def test_allow_start_must_be_below_stop():
    _issues, msg = errors(doc(allow=[{"start": "316M", "stop": "315M", "label": "x"}]))
    assert "start" in msg.lower() or "stop" in msg.lower()


def test_allow_rejects_both_start_and_start_hz():
    _issues, msg = errors(
        doc(allow=[{"start": "315M", "start_hz": 315_000_000, "stop": "316M"}])
    )
    assert "start" in msg and "not both" in msg


def test_allow_segment_must_name_a_configured_segment():
    _issues, msg = errors(
        doc(allow=[{"start": "315M", "stop": "316M", "segment": "nope"}])
    )
    assert "nope" in msg and "segment" in msg


def test_allow_rejects_unknown_keys_and_bad_types():
    _issues, msg = errors(doc(allow=[{"start": "315M", "stop": "316M", "labell": "x"}]))
    assert "labell" in msg
    _issues, msg = errors(doc(allow=[{"start": "315M", "stop": True}]))
    assert "stop" in msg


def test_block_and_allow_overlap_is_valid_but_warned():
    cfg = NodeConfig.from_dict(
        doc(
            allow=[{"start": "308M", "stop": "310M", "label": "maybe"}],
            block=[{"start": "309M", "stop": "311M", "label": "hostile"}],
        )
    )
    assert cfg.policy.allow and cfg.policy.block
    text = " ".join(config_warnings(cfg))
    assert "overlap" in text.lower() or "block" in text.lower()
