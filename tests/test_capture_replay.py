"""Capture-file format, record CLI, and replay of a (synthetic) 308 MHz fixture."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from quietroom.engine.plan import SweepPlan
from quietroom.radio.recorded import DEMO_BUG_HZ, demo_device

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic" / "planted-308mhz"
REAL_SLOT = Path(__file__).resolve().parents[1] / "fixtures" / "real" / "README.md"


def test_save_and_load_roundtrip(tmp_path):
    from quietroom.radio.capturefile import CaptureError, load_capture, save_capture

    plan = SweepPlan.search()
    demo = demo_device()
    baseline = list(demo.sweep(plan, cycles=3))
    live = [next(iter(demo.live_sweep(plan)))]
    iq = demo.capture_iq(DEMO_BUG_HZ, 2_000_000, 4096)
    dest = tmp_path / "cap"
    save_capture(
        dest,
        baseline=baseline,
        live=live,
        iq=iq,
        iq_center_hz=DEMO_BUG_HZ,
        iq_sample_rate=2_000_000,
        source="synthetic",
        label="unit-test capture",
        device=demo.probe(),
        plan=plan,
    )
    cap = load_capture(dest)
    assert cap.format == "quietroom-capture-v1"
    assert cap.source == "synthetic"
    assert cap.label == "unit-test capture"
    assert cap.plan.start_hz == plan.start_hz
    assert len(cap.baseline) == 3 and len(cap.live) == 1
    np.testing.assert_allclose(cap.live[0].power_dbm, live[0].power_dbm)
    np.testing.assert_allclose(cap.iq, iq)
    with pytest.raises(CaptureError, match="quietroom-capture"):
        save_capture(
            tmp_path / "bad",
            baseline=baseline,
            live=live,
            source="not-a-source",
            label="x",
            device=demo.probe(),
            plan=plan,
        )


def test_load_rejects_a_corrupt_or_empty_capture(tmp_path):
    from quietroom.radio.capturefile import CaptureError, load_capture

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(CaptureError):
        load_capture(empty)
    junk = tmp_path / "junk"
    junk.mkdir()
    (junk / "manifest.json").write_text("{")
    with pytest.raises(CaptureError):
        load_capture(junk)
    (junk / "manifest.json").write_text(json.dumps({"format": "nope"}))
    with pytest.raises(CaptureError, match="quietroom-capture-v1"):
        load_capture(junk)


def test_recorded_device_loads_a_capture_and_serves_baseline_then_live(tmp_path):
    from quietroom.radio.capturefile import save_capture
    from quietroom.radio.recorded import RecordedDevice

    plan = SweepPlan.search()
    demo = demo_device()
    dest = tmp_path / "cap"
    save_capture(
        dest,
        baseline=list(demo.sweep(plan, cycles=2)),
        live=[next(iter(demo.live_sweep(plan)))],
        source="synthetic",
        label="x",
        device=demo.probe(),
        plan=plan,
    )
    dev = RecordedDevice.from_path(dest)
    assert dev.probe().board
    clean = list(dev.sweep(plan, cycles=2))
    assert all(float(s.power_dbm.max()) < -50 for s in clean)
    live = next(iter(dev.live_sweep(plan)))
    assert live.power_dbm.max() == pytest.approx(-30.0)
    iq = dev.capture_iq(DEMO_BUG_HZ, 2_000_000, 16)
    assert iq.dtype == np.complex64 and len(iq) == 16


def test_record_demo_cli_writes_a_loadable_capture(tmp_path):
    from quietroom.cli import main
    from quietroom.radio.capturefile import load_capture

    dest = tmp_path / "out"
    rc = main([
        "--record", str(dest), "--demo", "--start", "300M", "--stop", "320M", "--bin", "25k",
    ])
    assert rc == 0
    cap = load_capture(dest)
    assert cap.source == "synthetic"
    assert "SYNTHETIC" in cap.label
    assert len(cap.baseline) >= 3 and len(cap.live) >= 1
    # The planted bin is in the live sweep, not the baseline.
    assert all(float(s.power_dbm.max()) < -50 for s in cap.baseline)
    assert any(abs(f - DEMO_BUG_HZ) <= cap.plan.bin_hz for f in cap.live[0].freqs_hz)


def test_replay_cli_of_a_capture_reports_the_308mhz_finding(tmp_path, capsys):
    from quietroom.cli import main

    dest = tmp_path / "out"
    assert main(["--record", str(dest), "--demo"]) == 0
    rc = main(["--recorded", str(dest)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "308.000" in out


def test_committed_synthetic_fixture_is_labeled_and_replays_308mhz(capsys):
    """CI replay of the checked-in fixture (synthetic, not a real radio capture)."""
    from quietroom.cli import main
    from quietroom.radio.capturefile import load_capture

    cap = load_capture(FIXTURE)
    assert cap.source == "synthetic"
    assert "SYNTHETIC" in cap.label
    rc = main(["--recorded", str(FIXTURE)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "308.000" in out


def test_real_capture_slot_is_documented():
    text = REAL_SLOT.read_text()
    assert "quietroom --record" in text
    assert "fixtures/real" in text
    assert "not a real capture" in text.lower() or "when a bench capture" in text.lower()


def test_node_once_on_a_matching_capture_reports_308mhz(tmp_path, capsys):
    from quietroom.cli import main as sweep_main
    from quietroom.node.cli import main as node_main

    dest = tmp_path / "out"
    assert sweep_main(["--record", str(dest), "--demo"]) == 0
    capsys.readouterr()
    cfg = tmp_path / "node.toml"
    cfg.write_text(
        """
[node]
id = "replay"
baseline_cycles = 5
[[segments]]
name = "covert-uhf"
start_hz = 300000000
stop_hz = 320000000
bin_hz = 25000
interval_s = 1
"""
    )
    rc = node_main(["--config", str(cfg), "--recorded", str(dest), "--once"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "308" in out


def test_recorded_capture_rejects_a_mismatched_plan(tmp_path):
    from quietroom.radio.capturefile import save_capture
    from quietroom.radio.device import DeviceError
    from quietroom.radio.recorded import RecordedDevice

    plan = SweepPlan.search()
    demo = demo_device()
    dest = tmp_path / "cap"
    save_capture(
        dest,
        baseline=list(demo.sweep(plan, cycles=2)),
        live=[next(iter(demo.live_sweep(plan)))],
        source="synthetic",
        label="x",
        device=demo.probe(),
        plan=plan,
    )
    dev = RecordedDevice.from_path(dest)
    other = SweepPlan.overview(2_400_000_000, 2_483_500_000, 100_000)
    with pytest.raises(DeviceError, match="does not match"):
        list(dev.sweep(other, cycles=1))
