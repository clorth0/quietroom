# Real radio captures

This directory is the slot for captures recorded on a bench (Pi + HackRF or
RTL-SDR). It ships empty on purpose. Add a directory here when a bench capture is available; this is not a real capture yet.

The checked-in file at `fixtures/synthetic/planted-308mhz` is **SYNTHETIC** —
it is generated from the demo device, not a recording from a real radio. Do
not overwrite it with a bench capture.

To add a real capture, on the Pi (see `packaging/bench-checklist.md`):

```
uv run quietroom --record fixtures/real/hackrf-empty-300-320 \
    --radio hackrf --start 300M --stop 320M --bin 25k
```

`manifest.json` must have `"source": "hackrf"` or `"source": "rtlsdr"` and a
label that does not say the file is synthetic. Replay with
`uv run quietroom --recorded fixtures/real/<name>`.
