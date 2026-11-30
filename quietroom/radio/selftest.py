"""Hardware self-test: probe a radio, time one sweep, report tools on PATH.

Used by ``quietroom --hw-check`` and ``quietroom-node --self-test``. With
``demo=True`` this never needs a radio. With a real radio it does more than
``probe()``: one sweep of the requested plan must complete and is timed.
"""
from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from quietroom.engine.plan import DEFAULT_START_HZ, DEFAULT_STOP_HZ, SweepPlan
from quietroom.radio.device import Device, DeviceInfo
from quietroom.radio.limits import DEFAULT_BIN_HZ

TOOLS = ("hackrf_info", "hackrf_sweep", "hackrf_transfer", "rtl_power", "rtl_sdr")


class SelfTestError(RuntimeError):
    """The self-test could not run (no radio, sweep failed)."""


@dataclass
class SelfTestReport:
    ok: bool
    plan: SweepPlan
    device: DeviceInfo | None = None
    sweep_ms: float | None = None
    bins: int = 0
    source: str = "none"
    error: str | None = None
    tools: dict[str, str | None] = field(default_factory=dict)


def _which(name: str) -> str | None:
    return shutil.which(name)


def list_tools(which: Callable[[str], str | None] = _which) -> dict[str, str | None]:
    return {name: which(name) for name in TOOLS}


def open_hackrf() -> Device | None:
    from quietroom.radio.hackrf import HackRFDevice

    dev = HackRFDevice()
    return dev if dev.probe() is not None else None


def open_rtlsdr() -> Device | None:
    from quietroom.radio.rtlsdr import RtlSdrDevice

    dev = RtlSdrDevice()
    return dev if dev.probe() is not None else None


def probe_available(
    radio: str = "auto",
    open_hackrf: Callable[[], Device | None] | None = None,
    open_rtlsdr: Callable[[], Device | None] | None = None,
) -> Device | None:
    """Return the first attached radio, or None. ``radio`` selects one kind."""
    hackrf = open_hackrf if open_hackrf is not None else globals()["open_hackrf"]
    rtlsdr = open_rtlsdr if open_rtlsdr is not None else globals()["open_rtlsdr"]
    if radio not in {"auto", "hackrf", "rtlsdr"}:
        raise ValueError(f"radio must be auto, hackrf or rtlsdr, got {radio!r}")
    if radio in {"auto", "hackrf"}:
        dev = hackrf()
        if dev is not None:
            return dev
        if radio == "hackrf":
            return None
    if radio in {"auto", "rtlsdr"}:
        return rtlsdr()
    return None


def _source_of(dev: Device) -> str:
    name = type(dev).__name__
    if name in {"DemoDevice", "StreamingDemoDevice"}:
        return "demo"
    if name == "RecordedDevice":
        return "synthetic"
    if name == "HackRFDevice":
        return "hackrf"
    if name == "RtlSdrDevice":
        return "rtlsdr"
    return name


def run_self_test(
    *,
    demo: bool = False,
    radio: str = "auto",
    device: Device | None = None,
    plan: SweepPlan | None = None,
    open_hackrf: Callable[[], Device | None] | None = None,
    open_rtlsdr: Callable[[], Device | None] | None = None,
    which: Callable[[str], str | None] = _which,
) -> SelfTestReport:
    """Probe, time one sweep, and return a report. Never raises for a missing radio."""
    plan = plan or SweepPlan.search(DEFAULT_START_HZ, DEFAULT_STOP_HZ, DEFAULT_BIN_HZ)
    tools = list_tools(which)
    dev = device
    if dev is None and demo:
        from quietroom.radio.recorded import demo_device

        dev = demo_device()
    if dev is None:
        dev = probe_available(radio, open_hackrf=open_hackrf, open_rtlsdr=open_rtlsdr)
    if dev is None:
        want = "a HackRF" if radio == "hackrf" else (
            "an RTL-SDR" if radio == "rtlsdr" else "a HackRF or RTL-SDR"
        )
        return SelfTestReport(
            ok=False,
            plan=plan,
            error=f"no radio detected. Connect {want}, or pass --demo.",
            tools=tools,
        )
    info = dev.probe()
    if info is None:
        return SelfTestReport(
            ok=False,
            plan=plan,
            error="no radio detected. Connect a HackRF or RTL-SDR, or pass --demo.",
            tools=tools,
        )
    t0 = time.perf_counter()
    try:
        spectra = list(dev.sweep(plan, cycles=1))
    except Exception as e:  # sweep failed: report, don't crash the CLI
        return SelfTestReport(
            ok=False,
            plan=plan,
            device=info,
            source=_source_of(dev),
            error=f"sweep failed: {type(e).__name__}: {e}",
            tools=tools,
        )
    ms = (time.perf_counter() - t0) * 1000
    if not spectra:
        return SelfTestReport(
            ok=False,
            plan=plan,
            device=info,
            sweep_ms=ms,
            source=_source_of(dev),
            error="sweep returned no spectra",
            tools=tools,
        )
    bins = int(len(spectra[0].freqs_hz))
    return SelfTestReport(
        ok=True,
        plan=plan,
        device=info,
        sweep_ms=ms,
        bins=bins,
        source=_source_of(dev),
        tools=tools,
    )


def format_report(report: SelfTestReport) -> str:
    """Human-readable self-test report (stdout)."""
    lines = ["Quietroom self-test"]
    if report.device is not None:
        d = report.device
        lines.append(f"  radio: {d.board} serial={d.serial} firmware={d.firmware}")
    else:
        lines.append("  radio: (none)")
    lines.append(f"  source: {report.source}")
    p = report.plan
    lines.append(
        f"  plan: {p.start_hz / 1e6:g}-{p.stop_hz / 1e6:g} MHz  "
        f"bin={p.bin_hz / 1e3:g} kHz  ({p.mode})"
    )
    if report.sweep_ms is not None:
        lines.append(f"  sweep: {report.sweep_ms:.2f} ms  {report.bins} bins")
    tools = "  ".join(
        f"{n}={'missing' if pth is None else pth}" for n, pth in report.tools.items()
    )
    if tools:
        lines.append(f"  tools: {tools}")
    if report.error:
        lines.append(f"  error: {report.error}")
    lines.append("ok" if report.ok else "FAIL")
    return "\n".join(lines) + "\n"


def report_to_cli(report: SelfTestReport, file: Any = None) -> int:
    print(format_report(report), end="", file=file)
    return 0 if report.ok else 1
