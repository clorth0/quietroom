"""Synthetic policy scenarios: precision and recall of allow/block against planted carriers.

Every scenario in this pack is SYNTHETIC — generated spectra, not recordings
from a real radio. The numbers are for this fixture pack only; they are not a
claim about field performance.

A prediction is an alert-grade finding (score >= min_score, default 80).
A prediction matches a ground-truth threat if the frequency is within
MATCH_HZ (50 kHz). Precision = TP / (TP + FP); recall = TP / (TP + FN).
When there are no predictions, precision is 1.0 if there were no threats
to miss as a false alarm, else 0.0. When there are no threats, recall is 1.0.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from quietroom.engine.baseline import build_baseline
from quietroom.engine.plan import SweepPlan
from quietroom.engine.pipeline import sweep_findings
from quietroom.engine.spectrum import PowerSpectrum
from quietroom.policy import AllowEntry, BlockEntry, Policy
from quietroom.radio.capturefile import load_capture, save_capture
from quietroom.radio.device import DeviceInfo
from quietroom.radio.recorded import DEMO_FLOOR_DBM, spectrum_grid

FORMAT_NOTE = (
    "SYNTHETIC — generated spectra, not a recording from a real radio. "
    "Precision and recall below are for this pack only."
)
MATCH_HZ = 50_000
MIN_SCORE = 80.0
PLAN = SweepPlan.search()
BUG = 308_000_000
KNOWN = 315_000_000
WEAK = 308_000_000
WEAK_DBM = -70.0
STRONG_DBM = -30.0


@dataclass(frozen=True)
class Scenario:
    """One labelled synthetic case: planted carriers, policy, expected threats."""

    name: str
    label: str
    plants: dict[int, float]
    policy: Policy
    threats: tuple[int, ...]
    min_score: float = MIN_SCORE
    source: str = "synthetic"


@dataclass
class ScenarioResult:
    name: str
    label: str
    source: str
    threats: tuple[int, ...]
    predicted: list[int]
    scores: dict[int, float]
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    synthetic: bool


def _hit(pred: int, threats: tuple[int, ...]) -> bool:
    return any(abs(pred - t) <= MATCH_HZ for t in threats)


def _metrics(threats: tuple[int, ...], predicted: list[int]) -> tuple[int, int, int, float, float]:
    matched: set[int] = set()
    tp = fp = 0
    for p in predicted:
        hits = [t for t in threats if abs(p - t) <= MATCH_HZ and t not in matched]
        if hits:
            matched.add(hits[0])
            tp += 1
        else:
            fp += 1
    fn = len(threats) - len(matched)
    if tp + fp == 0:
        precision = 1.0 if not threats else 0.0
    else:
        precision = tp / (tp + fp)
    recall = 1.0 if not threats else tp / (tp + fn)
    return tp, fp, fn, precision, recall


def pack() -> tuple[Scenario, ...]:
    """The checked-in SYNTHETIC scenario pack."""
    allow_known = Policy(allow=[AllowEntry(KNOWN - 500_000, KNOWN + 500_000, "known pager")])
    block_weak = Policy(block=[BlockEntry(WEAK - 50_000, WEAK + 50_000, "suspected bug")])
    return (
        Scenario(
            "clean-room",
            "Clean floor, no planted carriers. SYNTHETIC.",
            plants={},
            policy=Policy(),
            threats=(),
        ),
        Scenario(
            "planted-bug-308",
            "Strong 308 MHz plant, no policy. SYNTHETIC.",
            plants={BUG: STRONG_DBM},
            policy=Policy(),
            threats=(BUG,),
        ),
        Scenario(
            "allow-known-device",
            "Strong 315 MHz plant on the allowlist. SYNTHETIC.",
            plants={KNOWN: STRONG_DBM},
            policy=allow_known,
            threats=(),
        ),
        Scenario(
            "allow-does-not-hide-bug",
            "308 MHz threat plus an allowlisted 315 MHz device. SYNTHETIC.",
            plants={BUG: STRONG_DBM, KNOWN: STRONG_DBM},
            policy=allow_known,
            threats=(BUG,),
        ),
        Scenario(
            "block-escalates-weak",
            "Weak 308 MHz plant pushed over the alert threshold by a blocklist. SYNTHETIC.",
            plants={WEAK: WEAK_DBM},
            policy=block_weak,
            threats=(BUG,),
        ),
    )


def _live(plants: dict[int, float]) -> PowerSpectrum:
    grid = spectrum_grid(PLAN.start_hz, PLAN.stop_hz, PLAN.bin_hz, DEMO_FLOOR_DBM, 10.0)
    power = np.asarray(grid.power_dbm, dtype=float).copy()
    for hz, dbm in plants.items():
        idx = int(round((hz - PLAN.start_hz) / PLAN.bin_hz))
        if not 0 <= idx < len(power):
            raise ValueError(f"plant at {hz} Hz is outside the scenario plan")
        power[idx] = dbm
    return PowerSpectrum(grid.freqs_hz, power, 10.0)


def _baseline() -> list[PowerSpectrum]:
    return [
        spectrum_grid(PLAN.start_hz, PLAN.stop_hz, PLAN.bin_hz, DEMO_FLOOR_DBM, float(t))
        for t in (1.0, 2.0, 3.0, 4.0, 5.0)
    ]


def run_scenario(scenario: Scenario) -> ScenarioResult:
    live = _live(scenario.plants)
    base = build_baseline(_baseline())
    findings = sweep_findings(
        live, base, PLAN, policy=scenario.policy, segment="covert-uhf"
    )
    predicted = [
        int(round(f.candidate.center_freq_hz))
        for f in findings
        if f.score >= scenario.min_score
    ]
    scores = {
        int(round(f.candidate.center_freq_hz)): float(f.score)
        for f in findings
        if f.score >= scenario.min_score
    }
    tp, fp, fn, precision, recall = _metrics(scenario.threats, predicted)
    text = f"{scenario.label} {FORMAT_NOTE}"
    return ScenarioResult(
        name=scenario.name,
        label=text,
        source=scenario.source,
        threats=scenario.threats,
        predicted=predicted,
        scores=scores,
        tp=tp,
        fp=fp,
        fn=fn,
        precision=precision,
        recall=recall,
        synthetic=True,
    )


def run_pack(scenarios: tuple[Scenario, ...] | None = None) -> list[ScenarioResult]:
    return [run_scenario(s) for s in (scenarios or pack())]


def aggregate(results: list[ScenarioResult]) -> dict[str, Any]:
    tp = sum(r.tp for r in results)
    fp = sum(r.fp for r in results)
    fn = sum(r.fn for r in results)
    precision = 1.0 if tp + fp == 0 else tp / (tp + fp)
    recall = 1.0 if tp + fn == 0 else tp / (tp + fn)
    return {
        "synthetic": True,
        "note": FORMAT_NOTE,
        "scenarios": len(results),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
    }


def format_report(results: list[ScenarioResult]) -> str:
    agg = aggregate(results)
    lines = [
        "Synthetic policy scenario pack (not field performance)",
        FORMAT_NOTE,
        "",
        f"{'scenario':<28} {'TP':>3} {'FP':>3} {'FN':>3} {'prec':>6} {'rec':>6}",
    ]
    for r in results:
        lines.append(
            f"{r.name:<28} {r.tp:>3} {r.fp:>3} {r.fn:>3} "
            f"{r.precision:>6.2f} {r.recall:>6.2f}"
        )
    lines.append(
        f"{'OVERALL':<28} {agg['tp']:>3} {agg['fp']:>3} {agg['fn']:>3} "
        f"{agg['precision']:>6.2f} {agg['recall']:>6.2f}"
    )
    return "\n".join(lines)


def write_captures(dest: str | Path) -> Path:
    """Write each scenario as a quietroom-capture-v1 directory (stacked on #59)."""
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    info = DeviceInfo(serial="synthetic", board="PolicyScenario", firmware="n/a")
    for s in pack():
        save_capture(
            root / s.name,
            baseline=_baseline(),
            live=[_live(s.plants)],
            source="synthetic",
            label=s.label,
            device=info,
            plan=PLAN,
        )
    (root / "README.md").write_text(
        "# Synthetic policy scenarios\n\n"
        + FORMAT_NOTE
        + "\n\nEach subdirectory is a quietroom-capture-v1 recording generated "
        "from planted carriers. Replay with `quietroom --recorded DIR`. The "
        "allow/block lists live in the scenario pack, not in the capture.\n"
    )
    return root


def replay_capture(path: str | Path, policy: Policy, min_score: float = MIN_SCORE) -> list[int]:
    """Score the first live sweep of a quietroom-capture-v1 directory with policy."""
    cap = load_capture(path)
    base = build_baseline(cap.baseline)
    findings = sweep_findings(
        cap.live[0], base, cap.plan, policy=policy, segment="covert-uhf"
    )
    return [
        int(round(f.candidate.center_freq_hz))
        for f in findings
        if f.score >= min_score
    ]


def main(argv: list[str] | None = None) -> int:
    results = run_pack()
    print(format_report(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
