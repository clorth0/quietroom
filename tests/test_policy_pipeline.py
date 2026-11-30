"""Policy adjusts scores on the scoring seam; allow suppresses, block escalates."""
from __future__ import annotations

import numpy as np

from quietroom.engine.baseline import build_baseline
from quietroom.engine.plan import SweepPlan
from quietroom.engine.pipeline import sweep_findings
from quietroom.engine.score import assemble_finding, squash
from quietroom.engine.spectrum import PowerSpectrum
from quietroom.policy import ALLOW_ADJUST, BLOCK_ADJUST, AllowEntry, BlockEntry, Policy

_PLAN = SweepPlan.search(300_000_000, 320_000_000, 25_000)
_BUG = 308_000_000
_KNOWN = 315_000_000
_MIN_SCORE = 80.0


def _spectra(plants: dict[int, float] | None = None):
    freqs = np.arange(300e6, 320e6, 25e3)
    floor = np.full(len(freqs), -95.0)
    live = floor.copy()
    for hz, dbm in (plants or {}).items():
        idx = int(round((hz - 300e6) / 25e3))
        live[idx] = dbm
    base = build_baseline(
        [PowerSpectrum(freqs, floor.copy(), t) for t in (1.0, 2.0, 3.0)]
    )
    return PowerSpectrum(freqs, live, 10.0), base


def test_allow_suppresses_a_planted_carrier_below_the_alert_threshold():
    live, base = _spectra({_BUG: -30.0})
    bare = sweep_findings(live, base, _PLAN)
    assert bare and bare[0].score >= _MIN_SCORE
    pol = Policy(allow=[AllowEntry(_BUG - 50e3, _BUG + 50e3, "known pager")])
    allowed = sweep_findings(live, base, _PLAN, policy=pol, segment="uhf")
    assert allowed and allowed[0].score < _MIN_SCORE
    assert any("allowlist" in r for r in allowed[0].reasons)
    assert allowed[0].breakdown["policy"] == ALLOW_ADJUST
    # The adjustment is on raw_score, then re-squashed.
    assert abs(allowed[0].raw_score - (bare[0].raw_score + ALLOW_ADJUST)) < 1e-9
    assert abs(allowed[0].score - squash(allowed[0].raw_score)) < 1e-9


def test_block_escalates_a_weak_carrier_across_the_alert_threshold():
    live, base = _spectra({_BUG: -70.0})
    bare = sweep_findings(live, base, _PLAN)
    assert bare, "the weak plant must still be a candidate"
    assert bare[0].score < _MIN_SCORE
    pol = Policy(block=[BlockEntry(_BUG - 50e3, _BUG + 50e3, "suspected bug")])
    blocked = sweep_findings(live, base, _PLAN, policy=pol)
    assert blocked[0].score >= _MIN_SCORE
    assert any("blocklist" in r for r in blocked[0].reasons)
    assert blocked[0].breakdown["policy"] == BLOCK_ADJUST


def test_block_wins_when_allow_and_block_both_match():
    live, base = _spectra({_BUG: -30.0})
    pol = Policy(
        allow=[AllowEntry(_BUG - 1e6, _BUG + 1e6, "maybe")],
        block=[BlockEntry(_BUG - 50e3, _BUG + 50e3, "hostile")],
    )
    out = sweep_findings(live, base, _PLAN, policy=pol)
    assert out and out[0].breakdown["policy"] == BLOCK_ADJUST
    assert any("blocklist" in r for r in out[0].reasons)


def test_segment_scoped_allow_does_not_apply_to_another_segment():
    live, base = _spectra({_BUG: -30.0})
    pol = Policy(allow=[AllowEntry(_BUG - 50e3, _BUG + 50e3, "wifi only", segment="wifi24")])
    other = sweep_findings(live, base, _PLAN, policy=pol, segment="covert-uhf")
    same = sweep_findings(live, base, _PLAN, policy=pol, segment="wifi24")
    assert other[0].score >= _MIN_SCORE
    assert "policy" not in other[0].breakdown
    assert same[0].score < _MIN_SCORE


def test_assemble_finding_applies_policy_so_investigate_sees_it():
    live, base = _spectra({_BUG: -30.0})
    finding = sweep_findings(live, base, _PLAN)[0]
    pol = Policy(allow=[AllowEntry(_BUG - 50e3, _BUG + 50e3, "known")])
    rescored = assemble_finding(finding.candidate, policy=pol, segment="uhf")
    assert rescored.score < _MIN_SCORE
    assert any("allowlist" in r for r in rescored.reasons)
