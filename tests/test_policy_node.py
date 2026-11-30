"""The node daemon applies [[allow]] / [[block]] from the validated config."""
from __future__ import annotations

import numpy as np

from quietroom.config import NodeConfig
from quietroom.engine.spectrum import PowerSpectrum
from quietroom.node.service import MonitorService
from quietroom.radio.device import Device, DeviceInfo

BUG = 308_000_000
KNOWN = 315_000_000
MIN_SCORE = 80.0


class PlantingDevice(Device):
    """Clean baseline sweeps, then planted carriers on later ticks."""

    def __init__(self, plants: dict[int, float], n_clean: int = 3):
        self.plants = plants
        self.n_clean = n_clean
        self.served = 0

    def probe(self):
        return DeviceInfo("s", "PlantingDevice", "1")

    def sweep(self, plan, cycles=1):
        freqs = np.arange(plan.start_hz, plan.stop_hz, plan.bin_hz, dtype=float)
        floor = np.full(len(freqs), -95.0)
        for _ in range(cycles):
            clean = self.served < self.n_clean
            self.served += 1
            power = floor.copy()
            if not clean:
                for hz, dbm in self.plants.items():
                    idx = int(round((hz - plan.start_hz) / plan.bin_hz))
                    if 0 <= idx < len(power):
                        power[idx] = dbm
            yield PowerSpectrum(freqs, power, float(self.served))

    def capture_iq(self, center_hz, sample_rate, n_samples):
        return np.zeros(n_samples, dtype=np.complex64)


def _cfg(**extra):
    d = {
        "node": {"id": "n1", "baseline_cycles": 3, "poll_s": 1.0},
        "segments": [
            {
                "name": "covert-uhf",
                "start_hz": 300_000_000,
                "stop_hz": 320_000_000,
                "bin_hz": 25_000,
                "interval_s": 1,
            }
        ],
        "alerts": {"min_score": MIN_SCORE},
    }
    d.update(extra)
    return NodeConfig.from_dict(d)


def _alerts(events):
    out = []
    for ev in events:
        if ev.get("type") != "sweep":
            continue
        for f in ev.get("findings") or []:
            if f["score"] >= MIN_SCORE:
                out.append(f)
    return out


def test_allow_from_config_suppresses_the_known_device_but_not_the_bug():
    events: list = []
    svc = MonitorService(
        _cfg(
            allow=[{"start": "314.5M", "stop": "315.5M", "label": "known pager"}],
        ),
        PlantingDevice({BUG: -30.0, KNOWN: -30.0}, n_clean=3),
        sink=events.append,
    )
    svc.start()
    svc.tick(100.0)
    alerts = _alerts(events)
    freqs = [round(f["freq_hz"]) for f in alerts]
    assert BUG in freqs
    assert KNOWN not in freqs
    # The allowed carrier is still listed, just below the alert threshold.
    listed = [
        f
        for ev in events
        if ev.get("type") == "sweep"
        for f in ev.get("findings") or []
    ]
    known = [f for f in listed if abs(f["freq_hz"] - KNOWN) <= 50_000]
    assert known and known[0]["score"] < MIN_SCORE
    assert any("allowlist" in r for r in known[0]["reasons"])
