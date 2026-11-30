"""Terminal entry point: run a sweep-now scan and print ranked suspects."""
from __future__ import annotations

import argparse
from collections.abc import Sequence

from quietroom.bands import REGIONS, bands_for
from quietroom.audio.capture import (
    CaptureFailed,
    LiveBug,
    NoAudioMatch,
    audio_correlation_test,
)
from quietroom.engine.plan import SweepPlan, parse_freq_hz
from quietroom.engine.spectrum import Finding
from quietroom.radio.device import Device
from quietroom.radio.hackrf import (
    DEFAULT_LNA,
    DEFAULT_VGA,
    HackRFDevice,
    _check_gain,
)
from quietroom.radio.recorded import demo_device
from quietroom.scan import capture_baseline, confirmed_findings


def parse_freq(text: str) -> int:
    """Parse '308M', '433.92MHz', '2.4G', '25k' or bare Hz into integer Hz."""
    try:
        return parse_freq_hz(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def format_breakdown(f: Finding) -> str:
    parts = " ".join(f"{k}={v:+.0f}" for k, v in f.breakdown.items())
    parts += f" (raw {f.raw_score:.0f})"
    return parts


def format_findings(findings: list[Finding], verbose: bool = False) -> str:
    if not findings:
        return "No suspicious emitters found. Room looks clean."
    lines = [f"{'SCORE':>5}  {'FREQ (MHz)':>12}  {'BAND':<24}  REASONS"]
    for f in findings:
        mhz = f.candidate.center_freq_hz / 1e6
        lines.append(
            f"{f.score:5.0f}  {mhz:12.3f}  {f.band_label:<24}  "
            f"{', '.join(f.reasons)}"
        )
        if verbose:
            lines.append(f"{'':5}  {'':12}  {'':24}  score: {format_breakdown(f)}")
    return "\n".join(lines)


def format_verdict(
    freq_hz: float, verdict: LiveBug | NoAudioMatch | CaptureFailed
) -> str:
    mhz = freq_hz / 1e6
    if isinstance(verdict, LiveBug):
        return (f"{mhz:.3f} MHz: envelope correlates with room audio at "
                f"{verdict.correlation:.2f} -- LIKELY LIVE BUG")
    if isinstance(verdict, NoAudioMatch):
        return (f"{mhz:.3f} MHz: no audio correlation ({verdict.correlation:.2f}); "
                f"not a detectable live audio bug")
    if isinstance(verdict, CaptureFailed):
        return f"capture failed: {verdict.reason}"
    raise TypeError("format_verdict requires LiveBug, NoAudioMatch, or CaptureFailed")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="quietroom",
        description="Receive-only HackRF bug sweep. Frequencies accept k/M/G "
                    "suffixes (e.g. 300M, 433.92MHz, 2.4G); bare numbers are Hz.",
    )
    parser.add_argument("--demo", action="store_true",
                        help="run with no hardware using a synthetic planted bug")
    parser.add_argument("--record", metavar="DIR",
                        help="write a capture directory (sweeps + optional IQ) and exit")
    parser.add_argument("--recorded", metavar="DIR",
                        help="replay a capture directory instead of a live radio")
    parser.add_argument("--hw-check", action="store_true",
                        help="probe a radio, time one sweep, print a report, and exit")
    parser.add_argument("--radio", choices=("auto", "hackrf", "rtlsdr"), default="auto",
                        help="with --hw-check/--record: which radio to open (default auto)")
    default_plan = SweepPlan.search()
    parser.add_argument("--start", type=parse_freq, default=default_plan.start_hz,
                        help="sweep start frequency (default 300M)")
    parser.add_argument("--stop", type=parse_freq, default=default_plan.stop_hz,
                        help="sweep stop frequency (default 320M)")
    parser.add_argument("--bin", type=parse_freq, default=default_plan.bin_hz,
                        help="sweep bin width (default 25k; 2445 Hz-5M). Use a "
                             "coarser bin (e.g. 1M) with --overview for multi-GHz spans")
    parser.add_argument("--overview", action="store_true",
                        help="allow a bin wider than the narrowband threshold")
    parser.add_argument("--baseline-cycles", type=int, default=5,
                        help="number of sweeps to average into the baseline")
    parser.add_argument("--investigate", type=parse_freq, default=None,
                        metavar="FREQ",
                        help="run the audio-correlation test at this frequency")
    parser.add_argument("-k", "--threshold", dest="k", type=float, default=4.0,
                        help="flag bins this many std-devs above baseline (default 4)")
    parser.add_argument("--lna", type=int, default=DEFAULT_LNA,
                        help=f"HackRF LNA/IF gain dB, 0-40 step 8 (default {DEFAULT_LNA})")
    parser.add_argument("--vga", type=int, default=DEFAULT_VGA,
                        help=f"HackRF VGA/baseband gain dB, 0-62 step 2 (default {DEFAULT_VGA})")
    parser.add_argument("--amp", action="store_true",
                        help="enable the HackRF RF front-end amp (+~11 dB)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="show each finding's score breakdown")
    parser.add_argument("--region", choices=sorted(REGIONS), default="us",
                        help="band catalog used to explain known emitters")
    parser.add_argument("--live-sweeps", type=int, default=3,
                        help="live sweeps to take after the baseline")
    parser.add_argument("--min-hits", type=int, default=2,
                        help="report only emitters seen in at least this many live sweeps")
    args = parser.parse_args(argv)
    if sum(x is not None and x is not False for x in [args.record, args.recorded]) > 1:
        parser.error("use only one of --record and --recorded")
    if args.hw_check and (args.record or args.recorded or args.investigate is not None):
        parser.error("--hw-check cannot be combined with --record, --recorded or --investigate")
    if args.live_sweeps < 1 or not (1 <= args.min_hits <= args.live_sweeps):
        parser.error("need --live-sweeps >= 1 and 1 <= --min-hits <= --live-sweeps")
    bands = bands_for(args.region)
    try:
        _check_gain(args.lna, args.vga)
    except ValueError as e:
        parser.error(str(e))
    if args.k <= 0:
        parser.error("-k must be positive")
    try:
        plan = (SweepPlan.overview if args.overview else SweepPlan.search)(
            args.start, args.stop, args.bin,
        )
    except ValueError as e:
        parser.error(str(e))

    if args.hw_check:
        from quietroom.radio.selftest import report_to_cli, run_self_test

        return report_to_cli(run_self_test(demo=args.demo, radio=args.radio, plan=plan))

    if args.record:
        return _record(args, plan)

    if args.recorded:
        from quietroom.radio.recorded import RecordedDevice

        recorded = RecordedDevice.from_path(args.recorded)
        baseline = capture_baseline(recorded, plan, cycles=min(3, args.baseline_cycles))
        findings = confirmed_findings(
            recorded, baseline, args.live_sweeps, args.min_hits, plan,
            live=recorded.live_sweep(plan),
            bands=bands, k=args.k,
        )
        print(format_findings(findings, verbose=args.verbose))
        return 0

    if args.investigate is not None:
        if args.demo:
            # Run the real DSP on a synthetic room: the demo device emits an AM
            # bug carrying the test chirp, and the "mic" is a loopback.
            verdict = audio_correlation_test(
                demo_device(), args.investigate,
                play_record=lambda sig, fs: sig.astype(float),
            )
        else:
            radio = HackRFDevice(args.lna, args.vga, args.amp)
            if radio.probe() is None:
                print("HackRF not detected. Connect it, or use --demo.")
                return 1
            print("Playing test tone and listening on the suspect frequency...")
            verdict = audio_correlation_test(radio, args.investigate)
        print(format_verdict(float(args.investigate), verdict))
        return 1 if isinstance(verdict, CaptureFailed) else 0

    if args.demo:
        demo = demo_device()
        baseline = capture_baseline(demo, plan, cycles=3)
        findings = confirmed_findings(
            demo, baseline, args.live_sweeps, args.min_hits, plan,
            live=demo.live_sweep(plan),
            bands=bands, k=args.k,
        )
        print(format_findings(findings, verbose=args.verbose))
        return 0

    dev: Device = HackRFDevice(args.lna, args.vga, args.amp)
    if dev.probe() is None:
        print("HackRF not detected. Connect it, or use --demo.")
        return 1
    print("Capturing baseline; keep the area quiet...")
    baseline = capture_baseline(dev, plan, cycles=args.baseline_cycles)
    print("Sweeping for suspicious emitters...")
    findings = confirmed_findings(
        dev, baseline, args.live_sweeps, args.min_hits, plan,
        bands=bands, k=args.k,
    )
    print(format_findings(findings, verbose=args.verbose))
    return 0


SYNTHETIC_LABEL = (
    "Planted 308 MHz AM carrier against a -95 dBm floor. SYNTHETIC — not a "
    "recording from a real radio. Replace or add fixtures under fixtures/real/ "
    "when a bench capture is available."
)


def _record(args, plan) -> int:
    from quietroom.radio.capturefile import save_capture
    from quietroom.radio.device import DeviceError
    from quietroom.radio.hackrf import HackRFDevice
    from quietroom.radio.recorded import DEMO_BUG_HZ, demo_device
    from quietroom.radio.rtlsdr import RtlSdrDevice
    from quietroom.radio.selftest import probe_available

    dev: Device
    if args.demo:
        dev = demo_device()
        source = "synthetic"
        label = SYNTHETIC_LABEL
    else:
        if args.radio == "hackrf":
            dev = HackRFDevice(args.lna, args.vga, args.amp)
            if dev.probe() is None:
                print("HackRF not detected. Connect it, or use --demo.")
                return 1
            source = "hackrf"
        elif args.radio == "rtlsdr":
            dev = RtlSdrDevice()
            if dev.probe() is None:
                print("RTL-SDR not detected. Connect it, or use --demo.")
                return 1
            source = "rtlsdr"
        else:
            found = probe_available(args.radio)
            if found is None:
                print("No radio detected. Connect a HackRF or RTL-SDR, or use --demo.")
                return 1
            dev = found
            source = "hackrf" if type(dev).__name__ == "HackRFDevice" else "rtlsdr"
        label = f"Bench capture from {source}."
    n_base = max(1, args.baseline_cycles)
    n_live = max(1, args.live_sweeps)
    baseline = list(dev.sweep(plan, cycles=n_base))
    live_fn = getattr(dev, "live_sweep", None)
    if live_fn is not None:
        gen = live_fn(plan)
        live = [next(gen) for _ in range(n_live)]
    else:
        live = list(dev.sweep(plan, cycles=n_live))
    if not baseline or not live:
        print("quietroom: record got no sweeps")
        return 1
    iq = None
    center = int(plan.start_hz + (plan.stop_hz - plan.start_hz) / 2)
    if args.demo:
        center = DEMO_BUG_HZ
    try:
        iq = dev.capture_iq(center, 2_000_000, 4096)
    except (DeviceError, OSError):
        iq = None
    save_capture(
        args.record,
        baseline=baseline,
        live=live,
        source=source,
        label=label,
        device=dev.probe(),
        plan=plan,
        iq=iq,
        iq_center_hz=center if iq is not None else None,
        iq_sample_rate=2_000_000 if iq is not None else None,
    )
    print(f"wrote {args.record} ({source}, {len(baseline)} baseline, {len(live)} live)")
    return 0



if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
