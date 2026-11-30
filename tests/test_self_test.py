"""Hardware self-test / --hw-check: works without a radio via --demo."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from quietroom.engine.plan import SweepPlan
from quietroom.engine.spectrum import PowerSpectrum
from quietroom.radio.device import Device, DeviceInfo
from quietroom.radio.hackrf import HackRFDevice
from quietroom.radio.recorded import DemoDevice, RecordedDevice, StreamingDemoDevice
from quietroom.radio.rtlsdr import RtlSdrDevice


def test_self_test_demo_probes_and_times_a_sweep():
    from quietroom.radio.selftest import run_self_test

    report = run_self_test(demo=True)
    assert report.ok
    assert report.device is not None
    assert "Demo" in report.device.board or "demo" in report.device.serial
    assert report.sweep_ms is not None and report.sweep_ms >= 0
    assert report.bins >= 2
    assert report.plan.start_hz <= 308_000_000 < report.plan.stop_hz
    # No real radio is required.
    assert report.source in {"demo", "synthetic"}


def test_self_test_without_a_radio_fails_clearly():
    from quietroom.radio.selftest import run_self_test

    report = run_self_test(
        demo=False,
        open_hackrf=lambda: None,
        open_rtlsdr=lambda: None,
    )
    assert not report.ok
    assert report.device is None
    assert "no radio" in report.error.lower()
    assert "--demo" in report.error


def test_hw_check_and_node_self_test_cli_demo(capsys, tmp_path):
    from quietroom.cli import main as sweep_main
    from quietroom.node.cli import main as node_main

    rc = sweep_main(["--hw-check", "--demo"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "sweep" in out.lower()
    assert "ms" in out.lower() or "bins" in out.lower()

    cfg = tmp_path / "n.toml"
    cfg.write_text(
        """
[node]
id = "st"
[[segments]]
name = "covert-uhf"
start_hz = 300000000
stop_hz = 320000000
bin_hz = 25000
interval_s = 1
"""
    )
    rc = node_main(["--config", str(cfg), "--self-test", "--demo"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "sweep" in out.lower()


def test_self_test_cli_without_radio_exits_nonzero(monkeypatch, capsys):
    from quietroom.cli import main

    monkeypatch.setattr("quietroom.radio.selftest.probe_available", lambda *a, **k: None)
    rc = main(["--hw-check"])
    err = capsys.readouterr()
    text = err.err + err.out
    assert rc != 0
    assert "no radio" in text.lower() or "not detected" in text.lower()


def _flat(plan: SweepPlan, power: float = -90.0) -> PowerSpectrum:
    freqs = np.arange(plan.start_hz, plan.stop_hz, plan.bin_hz, dtype=float)
    return PowerSpectrum(freqs, np.full(len(freqs), power), 1.0)


def _stub(dev: Device, board: str) -> Device:
    info = DeviceInfo(serial="stub", board=board, firmware="test")
    dev.probe = lambda: info  # type: ignore[method-assign]
    dev.sweep = lambda plan, cycles=1: (_flat(plan) for _ in range(cycles))  # type: ignore[method-assign]
    dev.capture_iq = lambda *a, **k: np.zeros(8, dtype=np.complex64)  # type: ignore[method-assign]
    return dev


def test_self_test_accepts_every_production_device(tmp_path):
    """Guard: every built-in radio can be self-tested, not just the demo fake."""
    from quietroom.radio.selftest import run_self_test
    from quietroom.radio.capturefile import save_capture
    from quietroom.radio.recorded import demo_device

    plan = SweepPlan.search()
    demo = demo_device()
    cap = tmp_path / "cap"
    save_capture(
        cap,
        baseline=list(demo.sweep(plan, cycles=2)),
        live=[next(iter(demo.live_sweep(plan)))],
        source="synthetic",
        label="guard",
        device=demo.probe(),
        plan=plan,
    )
    devices: list[Device] = [
        DemoDevice(),
        StreamingDemoDevice(n_clean=1),
        RecordedDevice.from_path(cap),
        _stub(HackRFDevice(), "HackRF One"),
        _stub(RtlSdrDevice(), "RTL-SDR"),
    ]
    seen = {type(d).__name__ for d in devices}
    assert seen == {
        "DemoDevice", "StreamingDemoDevice", "RecordedDevice", "HackRFDevice", "RtlSdrDevice",
    }
    for dev in devices:
        report = run_self_test(device=dev, plan=plan)
        assert report.ok, (type(dev).__name__, report.error)
        assert report.sweep_ms is not None
        assert report.device is not None


@pytest.mark.skipif(os.environ.get("QUIETROOM_HW") != "1", reason="no SDR hardware attached")
def test_hardware_self_test_probes_and_times_a_sweep():
    """Live radio: more than probe(); a real sweep must be timed."""
    from quietroom.radio.selftest import run_self_test

    report = run_self_test(demo=False)
    assert report.ok
    assert report.device is not None
    assert report.sweep_ms is not None and report.sweep_ms > 0
    assert report.bins >= 2
    assert report.error is None


def test_bench_checklist_has_concrete_hackrf_and_rtlsdr_steps():
    text = (Path(__file__).resolve().parents[1] / "packaging" / "bench-checklist.md").read_text()
    for needle in (
        "quietroom-node --self-test",
        "quietroom --hw-check",
        "HackRF",
        "RTL-SDR",
        "rtl_power",
        "hackrf_info",
        "quietroom --record",
        "fixtures/real",
        "TimeoutStopSec",
        "expected",
    ):
        assert needle in text, f"checklist missing {needle!r}"
