# Synthetic policy scenarios

SYNTHETIC — generated spectra, not a recording from a real radio.
Precision and recall reported by `python -m quietroom.policyscenarios`
(or `tests/test_policy_scenarios.py`) are for this pack only; they are
not a claim about field performance.

The scenarios themselves are defined in `quietroom/policyscenarios.py`
and written on demand as `quietroom-capture-v1` directories (the #59
bench-kit format). Replay a generated directory with
`quietroom --recorded DIR`. Allow/block lists live in the pack, not in
the capture.
