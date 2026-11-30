"""A SIGTERM during baseline capture must not adopt a partial baseline.

Decision (pinned here): discard every sweep collected for that segment,
leave any previous baseline in place (or none, if this was the first
capture), and return so shutdown can flush and close. A short capture is
not a valid baseline: ``build_baseline`` will average even one sweep.
"""
from __future__ import annotations

import threading

import numpy as np

from quietroom.config import NodeConfig
from quietroom.engine.spectrum import PowerSpectrum
from quietroom.node.rebaseline import RecaptureReason
from quietroom.node.service import MonitorService
from quietroom.radio.device import Device, DeviceInfo
from quietroom.store import Store

ROUNDS = 40
CYCLES = 5


def _cfg(tmp_path, cycles=CYCLES):
    return NodeConfig.from_dict(
        {
            "node": {"id": "n1", "baseline_cycles": cycles, "poll_s": 0.1},
            "segments": [
                {
                    "name": "uhf",
                    "start_hz": 300_000_000,
                    "stop_hz": 301_000_000,
                    "bin_hz": 25_000,
                    "interval_s": 60,
                }
            ],
            "store": {"path": str(tmp_path / "n.db")},
        }
    )


class GatedDevice(Device):
    """Yields one sweep, then waits; used to inject a stop mid-capture."""

    def __init__(self, release: threading.Event, entered: threading.Event, hold_after=1):
        self.release = release
        self.entered = entered
        self.hold_after = hold_after
        self.sweeps = 0

    def probe(self):
        return DeviceInfo("s", "Gated", "1")

    def sweep(self, plan, cycles=1):
        freqs = np.arange(plan.start_hz, plan.stop_hz, plan.bin_hz, dtype=float)
        floor = np.full(len(freqs), -95.0)
        for _ in range(cycles):
            self.sweeps += 1
            if self.sweeps > self.hold_after:
                self.entered.set()
                assert self.release.wait(5), "test did not release the gated sweep"
            yield PowerSpectrum(freqs, floor.copy(), float(self.sweeps))

    def capture_iq(self, center_hz, sample_rate, n_samples):
        return np.zeros(n_samples, dtype=np.complex64)


def test_stop_during_baseline_capture_discards_the_partial_sweeps(tmp_path):
    path = tmp_path / "n.db"
    release, entered = threading.Event(), threading.Event()
    dev = GatedDevice(release, entered, hold_after=1)
    stop = threading.Event()
    seen: dict = {}

    def run_start():
        store = Store(path)
        svc = MonitorService(_cfg(tmp_path), dev, store=store)
        svc.stop_event = stop
        svc.start()
        seen["baselines"] = dict(svc.baselines)
        seen["last_error"] = svc.last_error
        store.close()

    t = threading.Thread(target=run_start)
    t.start()
    assert entered.wait(5)
    stop.set()
    release.set()
    t.join(5)
    assert not t.is_alive()
    # The in-flight sweep finished, then the stop was noticed; nothing
    # from this capture may be adopted.
    assert "uhf" not in seen["baselines"]
    assert dev.sweeps < CYCLES
    assert seen["last_error"] is not None and "partial" in seen["last_error"]
    store = Store(path)
    assert store.baseline_versions("n1", "uhf") == []
    store.close()


def test_stop_during_recapture_keeps_the_previous_baseline(tmp_path):
    path = tmp_path / "n.db"
    first_done, go, entered, release, stop = (threading.Event() for _ in range(5))
    dev = GatedDevice(release, entered, hold_after=1)
    seen: dict = {}

    def worker():
        store = Store(path)
        quiet = GatedDevice(threading.Event(), threading.Event(), hold_after=99)
        quiet.release.set()
        svc = MonitorService(_cfg(tmp_path), quiet, store=store)
        svc.start()
        seen["kept"] = svc.baselines["uhf"]
        seen["versions"] = list(store.baseline_versions("n1", "uhf"))
        first_done.set()
        assert go.wait(5)
        svc.device = dev
        svc.stop_event = stop
        svc._recapture(svc.config.segments[0], svc.clock(), RecaptureReason.MAX_AGE, {})
        seen["after"] = svc.baselines.get("uhf")
        seen["last_error"] = svc.last_error
        store.close()

    t = threading.Thread(target=worker)
    t.start()
    assert first_done.wait(5)
    go.set()
    assert entered.wait(5)
    stop.set()
    release.set()
    t.join(5)
    assert not t.is_alive()
    assert seen["after"] is seen["kept"]
    assert seen["last_error"] is not None and "partial" in seen["last_error"]
    store = Store(path)
    assert store.baseline_versions("n1", "uhf") == seen["versions"]
    store.close()


def test_a_completed_capture_is_still_adopted(tmp_path):
    store = Store(tmp_path / "n.db")
    dev = GatedDevice(threading.Event(), threading.Event(), hold_after=99)
    dev.release.set()
    svc = MonitorService(_cfg(tmp_path), dev, store=store)
    svc.start()
    assert "uhf" in svc.baselines
    assert store.baseline_versions("n1", "uhf")
    assert dev.sweeps == CYCLES
    store.close()


def test_stop_during_capture_is_stable_across_forty_rounds(tmp_path):
    for r in range(ROUNDS):
        d = tmp_path / f"r{r}"
        d.mkdir()
        path = d / "n.db"
        release, entered = threading.Event(), threading.Event()
        dev = GatedDevice(release, entered, hold_after=1)
        stop = threading.Event()
        seen: dict = {}

        def run_start(path=path, dev=dev, stop=stop, seen=seen, d=d):
            store = Store(path)
            svc = MonitorService(_cfg(d), dev, store=store)
            svc.stop_event = stop
            svc.start()
            seen["baselines"] = dict(svc.baselines)
            store.close()

        t = threading.Thread(target=run_start)
        t.start()
        assert entered.wait(5), r
        stop.set()
        release.set()
        t.join(5)
        assert not t.is_alive(), r
        assert "uhf" not in seen["baselines"], r
        store = Store(path)
        assert store.baseline_versions("n1", "uhf") == [], r
        store.close()
