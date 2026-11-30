"""On-disk capture format: real or synthetic sweeps (and optional IQ) for replay.

A capture is a directory:

* ``manifest.json`` — format, source, label, plan, device, file names
* ``sweeps.npz`` — shared frequency grid plus baseline and live power arrays
* ``iq.npz`` — optional complex64 IQ plus center/rate

``source`` is ``synthetic`` (generated, not a radio), ``hackrf``, or ``rtlsdr``.
Synthetic fixtures must say so in ``label``.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np

from quietroom.engine.plan import SweepPlan
from quietroom.engine.spectrum import PowerSpectrum
from quietroom.radio.device import DeviceInfo

FORMAT = "quietroom-capture-v1"
SOURCES = frozenset({"synthetic", "hackrf", "rtlsdr"})
Source = Literal["synthetic", "hackrf", "rtlsdr"]


class CaptureError(ValueError):
    """The path is not a valid quietroom capture."""


@dataclass
class Capture:
    """A loaded capture, ready to wrap in :class:`RecordedDevice`."""

    path: Path
    format: str
    source: str
    label: str
    plan: SweepPlan
    device: DeviceInfo | None
    baseline: list[PowerSpectrum]
    live: list[PowerSpectrum]
    iq: np.ndarray | None = None
    iq_center_hz: int | None = None
    iq_sample_rate: int | None = None
    created_utc: str | None = None


def _as_path(path: str | Path) -> Path:
    return Path(path)


def _grid(spectra: list[PowerSpectrum]) -> np.ndarray:
    freqs = np.asarray(spectra[0].freqs_hz, dtype=float)
    for s in spectra[1:]:
        if not np.array_equal(np.asarray(s.freqs_hz, dtype=float), freqs):
            raise CaptureError("every sweep in a capture must share one frequency grid")
    return freqs


def _stack(spectra: list[PowerSpectrum], freqs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    power = np.stack([np.asarray(s.power_dbm, dtype=float) for s in spectra])
    ts = np.array([float(s.timestamp) for s in spectra], dtype=float)
    if power.shape[1] != len(freqs):
        raise CaptureError("power arrays do not match the frequency grid")
    return power, ts


def save_capture(
    path: str | Path,
    *,
    baseline: list[PowerSpectrum],
    live: list[PowerSpectrum],
    source: str,
    label: str,
    device: DeviceInfo | None,
    plan: SweepPlan,
    iq: np.ndarray | None = None,
    iq_center_hz: int | None = None,
    iq_sample_rate: int | None = None,
) -> Path:
    """Write a capture directory. Overwrites an existing capture at ``path``."""
    if source not in SOURCES:
        raise CaptureError(
            f"source must be one of {sorted(SOURCES)} (quietroom-capture-v1), got {source!r}"
        )
    if not baseline:
        raise CaptureError("a capture needs at least one baseline sweep")
    if not live:
        raise CaptureError("a capture needs at least one live sweep")
    if not str(label).strip():
        raise CaptureError("a capture needs a non-empty label")
    dest = _as_path(path)
    dest.mkdir(parents=True, exist_ok=True)
    freqs = _grid(list(baseline) + list(live))
    b_power, b_ts = _stack(list(baseline), freqs)
    l_power, l_ts = _stack(list(live), freqs)
    np.savez_compressed(
        dest / "sweeps.npz",
        freqs_hz=freqs,
        baseline_power=b_power,
        baseline_ts=b_ts,
        live_power=l_power,
        live_ts=l_ts,
    )
    iq_meta: dict | None = None
    if iq is not None:
        samples = np.asarray(iq, dtype=np.complex64).reshape(-1)
        np.savez_compressed(
            dest / "iq.npz",
            samples=samples,
            center_hz=np.int64(0 if iq_center_hz is None else iq_center_hz),
            sample_rate=np.int64(0 if iq_sample_rate is None else iq_sample_rate),
        )
        iq_meta = {
            "file": "iq.npz",
            "center_hz": None if iq_center_hz is None else int(iq_center_hz),
            "sample_rate": None if iq_sample_rate is None else int(iq_sample_rate),
            "n_samples": int(samples.size),
        }
    info = None if device is None else {
        "serial": device.serial, "board": device.board, "firmware": device.firmware
    }
    manifest = {
        "format": FORMAT,
        "source": source,
        "label": str(label),
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device": info,
        "plan": {
            "start_hz": int(plan.start_hz),
            "stop_hz": int(plan.stop_hz),
            "bin_hz": int(plan.bin_hz),
            "mode": plan.mode,
        },
        "sweeps": {
            "file": "sweeps.npz",
            "baseline_count": len(baseline),
            "live_count": len(live),
        },
        "iq": iq_meta,
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return dest


def _spectra(freqs: np.ndarray, power: np.ndarray, ts: np.ndarray) -> list[PowerSpectrum]:
    if power.ndim != 2 or len(power) != len(ts):
        raise CaptureError("sweeps.npz power/timestamp shapes do not match")
    return [
        PowerSpectrum(np.asarray(freqs, dtype=float), np.asarray(p, dtype=float), float(t))
        for p, t in zip(power, ts, strict=True)
    ]


def load_capture(path: str | Path) -> Capture:
    """Read a capture directory; raises :class:`CaptureError` if it is not one."""
    dest = _as_path(path)
    man_path = dest / "manifest.json"
    if not man_path.is_file():
        raise CaptureError(f"{dest} is not a quietroom capture (missing manifest.json)")
    try:
        manifest = json.loads(man_path.read_text())
    except json.JSONDecodeError as e:
        raise CaptureError(f"{dest}: manifest.json is not valid JSON: {e}") from e
    if not isinstance(manifest, dict):
        raise CaptureError(f"{dest}: manifest.json must be an object")
    fmt = manifest.get("format")
    if fmt != FORMAT:
        raise CaptureError(
            f"{dest}: format must be {FORMAT} (quietroom-capture-v1), got {fmt!r}"
        )
    source = manifest.get("source")
    if source not in SOURCES:
        raise CaptureError(
            f"{dest}: source must be one of {sorted(SOURCES)}, got {source!r}"
        )
    label = manifest.get("label")
    if not isinstance(label, str) or not label.strip():
        raise CaptureError(f"{dest}: manifest is missing a label")
    plan_d = manifest.get("plan")
    if not isinstance(plan_d, dict):
        raise CaptureError(f"{dest}: manifest is missing a plan")
    try:
        mode = plan_d.get("mode", "search")
        ctor = SweepPlan.overview if mode == "overview" else SweepPlan.search
        plan = ctor(int(plan_d["start_hz"]), int(plan_d["stop_hz"]), int(plan_d["bin_hz"]))
    except (KeyError, TypeError, ValueError) as e:
        raise CaptureError(f"{dest}: invalid plan in manifest: {e}") from e
    sweeps_meta = manifest.get("sweeps") or {}
    sweeps_name = sweeps_meta.get("file", "sweeps.npz")
    sweeps_path = dest / str(sweeps_name)
    if not sweeps_path.is_file():
        raise CaptureError(f"{dest}: missing {sweeps_name}")
    try:
        with np.load(sweeps_path) as data:
            freqs = data["freqs_hz"]
            baseline = _spectra(freqs, data["baseline_power"], data["baseline_ts"])
            live = _spectra(freqs, data["live_power"], data["live_ts"])
    except (OSError, KeyError, ValueError, CaptureError) as e:
        raise CaptureError(f"{dest}: cannot read {sweeps_name}: {e}") from e
    if not baseline or not live:
        raise CaptureError(f"{dest}: a capture needs baseline and live sweeps")
    device = None
    info = manifest.get("device")
    if isinstance(info, dict) and info.get("board"):
        device = DeviceInfo(
            serial=str(info.get("serial") or ""),
            board=str(info.get("board") or ""),
            firmware=str(info.get("firmware") or ""),
        )
    iq = None
    iq_center = iq_rate = None
    iq_meta = manifest.get("iq")
    if isinstance(iq_meta, dict) and iq_meta.get("file"):
        iq_path = dest / str(iq_meta["file"])
        if not iq_path.is_file():
            raise CaptureError(f"{dest}: missing {iq_meta['file']}")
        with np.load(iq_path) as data:
            iq = np.asarray(data["samples"], dtype=np.complex64).reshape(-1)
            if "center_hz" in data:
                iq_center = int(data["center_hz"])
            if "sample_rate" in data:
                iq_rate = int(data["sample_rate"])
    return Capture(
        path=dest,
        format=FORMAT,
        source=str(source),
        label=label,
        plan=plan,
        device=device,
        baseline=baseline,
        live=live,
        iq=iq,
        iq_center_hz=iq_center,
        iq_sample_rate=iq_rate,
        created_utc=(
            manifest.get("created_utc")
            if isinstance(manifest.get("created_utc"), str)
            else None
        ),
    )
