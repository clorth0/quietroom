# Hardware-in-the-loop

Without hardware (default): `tools/soak.py` runs the real pipeline against
the streaming demo device, `tests/test_self_test.py` covers `--hw-check` /
`--self-test --demo`, and `tests/test_capture_replay.py` replays the
**synthetic** fixture at `fixtures/synthetic/planted-308mhz`. The live
hardware self-test is skipped unless `QUIETROOM_HW=1`.

With hardware (Pi + HackRF/RTL-SDR on a self-hosted runner): dispatch
`.github/workflows/hardware.yml` manually, or run the steps in
`packaging/bench-checklist.md`. That checklist is the bench procedure:
probe and timed sweep, record/replay, USB reset recovery, RTL-SDR
gain/integration, a clean SIGTERM, and an optional 24 h soak.
