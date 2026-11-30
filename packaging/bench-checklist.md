# Bench checklist (Pi + HackRF, then RTL-SDR)

Run these on a Raspberry Pi (or similar board) with the radio attached. Expected
output is what this release prints; if yours differs, note the actual text and
the timing. None of this has a substitute in CI: the checked-in
`fixtures/synthetic/planted-308mhz` fixture is **SYNTHETIC**, not a recording
from a real radio.

Install first (see `packaging/install.sh` or `uv sync` from a clone). Commands
below assume `quietroom` and `quietroom-node` are on `PATH`.

## 0. Common setup

```
hackrf_info          # or: rtl_test -t   for the RTL-SDR pass
uv run quietroom --hw-check --demo
```

Expected from the demo self-test (exit 0):

```
Quietroom self-test
  radio: DemoDevice serial=demo firmware=n/a
  source: demo
  plan: 300-320 MHz  bin=25 kHz  (search)
  sweep: <a few ms>  800 bins
  tools: hackrf_info=...  hackrf_sweep=...  ...
ok
```

`tools:` should show a path, not `missing`, for the radio you are about to
test (`hackrf_info` / `hackrf_sweep` for HackRF; `rtl_power` / `rtl_sdr` for
RTL-SDR). If the udev rules are installed (`packaging/udev/99-quietroom-sdr.rules`),
the tools should work as a non-root user.

## 1. HackRF — probe and timed sweep

Connect the HackRF (ANT500 or similar). Then:

```
hackrf_info
uv run quietroom --hw-check --radio hackrf --start 300M --stop 320M --bin 25k
uv run quietroom-node --self-test --radio hackrf
```

Expected:

- `hackrf_info` prints a board and serial, and exits 0.
- Both self-tests exit 0. The report's `radio:` line names a HackRF board,
  `source: hackrf`, and `sweep:` shows a time in ms and a bin count (800 bins
  for 300-320 MHz at 25 kHz). A sweep that takes many seconds, or a `FAIL` /
  `error: sweep failed`, is a fail: note the message and try a USB cable/port.
- `quietroom --hw-check` with the HackRF unplugged exits non-zero and prints
  `error: no radio detected. Connect a HackRF, or pass --demo.`

Write down: board, serial, `sweep:` milliseconds.

## 2. HackRF — record a real capture

Room as quiet as you can make it (no planted transmitter for the "empty" file).
Then, if you have a known test beacon or can plant a 308 MHz (or similar) source,
record a second capture with it on.

```
uv run quietroom --record fixtures/real/hackrf-empty-300-320 \
    --radio hackrf --start 300M --stop 320M --bin 25k --baseline-cycles 5 --live-sweeps 3

# with a known source on, if you have one:
uv run quietroom --record fixtures/real/hackrf-planted \
    --radio hackrf --start 300M --stop 320M --bin 25k --baseline-cycles 5 --live-sweeps 3
```

Expected:

```
wrote fixtures/real/hackrf-empty-300-320 (hackrf, 5 baseline, 3 live)
```

`fixtures/real/<name>/manifest.json` has `"source": "hackrf"` and a label that
does **not** contain `SYNTHETIC`. Replay the empty capture (it should stay
quiet unless something in the room was transmitting):

```
uv run quietroom --recorded fixtures/real/hackrf-empty-300-320
```

Replay the planted capture only after you have one; it should list the planted
frequency.

Copy those directories off the Pi if you want them in the repo later. Do not
replace `fixtures/synthetic/planted-308mhz` with a real capture; add beside it
under `fixtures/real/`.

## 3. HackRF — USB unplug/replug recovery

During `uv run quietroom-node --self-test --radio hackrf` or a short
`quietroom-node --config ...` run, unplug the HackRF, wait 5 s, plug it back
in, and run `--self-test` again.

Expected: the first run may `FAIL` with a sweep or probe error after unplug
(note the exact message). After replug, `--self-test` exits 0 again without a
reboot. If it does not, note whether a USB reset (`sudo udevadm trigger` or
replugging the hub) recovers it.

## 4. RTL-SDR — same probe, sweep, and record (separately)

Disconnect the HackRF. Connect the RTL-SDR. The RTL-SDR's useful range is
roughly 24 MHz–1.766 GHz; 300-320 MHz is inside it.

```
rtl_test -t          # or: which rtl_power && which rtl_sdr
uv run quietroom --hw-check --radio rtlsdr --start 300M --stop 320M --bin 25k
uv run quietroom-node --self-test --radio rtlsdr
uv run quietroom --record fixtures/real/rtlsdr-empty-300-320 \
    --radio rtlsdr --start 300M --stop 320M --bin 25k --baseline-cycles 5 --live-sweeps 3
```

Expected: `source: rtlsdr`, exit 0, a `sweep:` time and 800 bins, and
`wrote fixtures/real/rtlsdr-empty-300-320 (rtlsdr, 5 baseline, 3 live)`.
`--radio rtlsdr` with the stick unplugged exits non-zero (`Connect an RTL-SDR`).
Gain/integration: if the empty replay is noisy or the sweep is much slower than
the HackRF, note `sweep:` ms and whether changing the default gain in
`RtlSdrDevice` would be needed. This is the "RTL-SDR gain/integration" item.

## 5. Node daemon: cadence, CPU, and a clean stop

Use a one-segment config (300-320 MHz, `interval_s = 2`, `poll_s = 0.5`) and
the HackRF (or `--recorded` of a real capture, or `--demo` only as a software
check). Start it, wait ~20 s, then `systemctl stop` or `kill -TERM`.

Expected (same bar as CI on `--demo`): tick gaps about 2.0 s, CPU well under
25% of one core, SIGTERM exits 0 within a few seconds, no `node.db-wal` /
`-shm` left behind. The unit's `TimeoutStopSec=60` must not fire.

## 6. Optional 24 h soak

```
# software loop (no radio) — always safe:
uv run python tools/soak.py 200

# on the Pi with the radio, leave quietroom-node running for 24 h, then
# inspect the journal and store for errors, USB drops, and thermal throttling
# (vcgencmd get_throttled). Note CPU temperature and any restarts.
```

Expected for `tools/soak.py 200`: `"errors": 0` and at least one finding
(that tool uses the synthetic demo device).

## 7. What to bring back

- The self-test reports (HackRF and RTL-SDR), including `sweep:` ms
- Whether USB replug recovered without a reboot
- The `fixtures/real/...` directories (manifest + npz), if they can be shared
- Soak notes (temperature, drops, unexpected findings)
