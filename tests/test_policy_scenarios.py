"""Precision and recall of the SYNTHETIC policy scenario pack (not field numbers)."""
from __future__ import annotations

from pathlib import Path

from quietroom.policyscenarios import (
    FORMAT_NOTE,
    MIN_SCORE,
    aggregate,
    format_report,
    pack,
    replay_capture,
    run_pack,
    write_captures,
)
from quietroom.radio.capturefile import load_capture

FIXTURE_308 = (
    Path(__file__).resolve().parents[1] / "fixtures" / "synthetic" / "planted-308mhz"
)


def test_every_scenario_is_labelled_synthetic():
    for s in pack():
        assert s.source == "synthetic"
        assert "SYNTHETIC" in s.label
    assert "SYNTHETIC" in FORMAT_NOTE
    assert "not a recording" in FORMAT_NOTE.lower() or "not a recording" in FORMAT_NOTE


def test_synthetic_pack_precision_and_recall_are_perfect():
    results = run_pack()
    report = format_report(results)
    print("\n" + report)
    assert "SYNTHETIC" in report
    assert "not field" in report.lower() or "not a recording" in report.lower()
    agg = aggregate(results)
    assert agg["synthetic"] is True
    assert agg["fp"] == 0 and agg["fn"] == 0
    assert agg["tp"] >= 3  # bug, bug-beside-allowed, blocked-weak
    assert agg["precision"] == 1.0 and agg["recall"] == 1.0
    by_name = {r.name: r for r in results}
    assert by_name["clean-room"].precision == 1.0 and by_name["clean-room"].recall == 1.0
    assert by_name["planted-bug-308"].tp == 1 and by_name["planted-bug-308"].fp == 0
    assert by_name["allow-known-device"].fp == 0
    assert by_name["allow-does-not-hide-bug"].tp == 1
    assert by_name["allow-does-not-hide-bug"].fp == 0
    assert by_name["block-escalates-weak"].tp == 1


def test_scenario_captures_use_the_bench_kit_format_and_replay(tmp_path):
    root = write_captures(tmp_path / "policy-scenarios")
    names = {s.name for s in pack()}
    found = {p.name for p in root.iterdir() if p.is_dir()}
    assert names <= found
    for s in pack():
        cap = load_capture(root / s.name)
        assert cap.format == "quietroom-capture-v1"
        assert cap.source == "synthetic"
        assert "SYNTHETIC" in cap.label
        predicted = replay_capture(root / s.name, s.policy, s.min_score)
        from quietroom.policyscenarios import run_scenario

        direct = run_scenario(s)
        assert predicted == direct.predicted


def test_existing_synthetic_308_fixture_is_a_threat_without_policy():
    """The #59 planted-308mhz capture is one SYNTHETIC true positive with no policy."""
    cap = load_capture(FIXTURE_308)
    assert cap.source == "synthetic" and "SYNTHETIC" in cap.label
    from quietroom.policy import Policy

    predicted = replay_capture(FIXTURE_308, Policy(), MIN_SCORE)
    assert any(abs(f - 308_000_000) <= 50_000 for f in predicted)
