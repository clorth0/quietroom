# Quietroom

[![CI](https://github.com/clorth0/quietroom/actions/workflows/ci.yml/badge.svg)](https://github.com/clorth0/quietroom/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/clorth0/quietroom)](LICENSE)

Receive-only RF bug-sweep tool. Quietroom hunts for hidden transmitters in a
space you own or are authorized to sweep, by learning a clean baseline and
flagging emitters that do not belong. Findings are ranked and explained in
plain language. See [SECURITY.md](SECURITY.md) for scope and intended use.

It can drive a HackRF One or an RTL-SDR, run a one-shot sweep from the
terminal or a localhost web UI, and run unattended as a floor-monitoring node
that heartbeats and uploads events to a central collector.

## Status

**0.4.0** (version prepared in-tree; the `v0.4.0` GitHub tag is not pushed
until the release is approved). The detection engine, HackRF and RTL-SDR
radio layers, audio-correlation test, terminal CLI, localhost web UI,
headless `quietroom-node` daemon, and `quietroom-central` fleet ingest are
implemented and covered by a hardware-free test suite.

Detection thresholds and scoring weights have not yet been tuned against
recordings from a real radio; treat scores as triage, not proof. A bench
procedure for a Pi + HackRF / RTL-SDR lives in `packaging/` (see also the
bench-kit pull request, if it is not merged yet).

## Install

Requirements:

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- For a HackRF: host tools on your `PATH` (`hackrf_info`, `hackrf_sweep`,
  `hackrf_transfer`): `brew install hackrf` (macOS) or
  `sudo apt install hackrf` (Debian/Ubuntu)
- For an RTL-SDR: `rtl_power` and `rtl_sdr` (from `librtlsdr` / `rtl-sdr`)
- For the audio-correlation test only: PortAudio (`brew install portaudio` /
  `sudo apt install libportaudio2`) plus a speaker and microphone in the room

```
git clone https://github.com/clorth0/quietroom.git
cd quietroom
uv sync                    # runtime deps + dev tools (pytest, ruff, mypy)
uv sync --extra audio      # optional: speaker/mic for --investigate
uv run pytest              # hardware-free test suite
uv run quietroom --demo    # try it with no radio attached
```

To install a monitoring node on Raspberry Pi OS / Debian, see
[`packaging/install.sh`](packaging/install.sh) and the unit in
[`packaging/systemd/`](packaging/systemd/). Deployment hardening, fleet mTLS,
and baseline operations are documented under [`packaging/`](packaging/).

## Usage

Frequencies accept `k`/`M`/`G` suffixes (`300M`, `433.92MHz`, `2.4G`, `25k`);
bare numbers are Hz.

### Sweep now (CLI)

```
# Sweep 300-470 MHz at 25 kHz resolution: capture a baseline, then look for
# new emitters. Keep the room quiet and suspected bugs "off" (or out of the
# room) during the baseline if you can.
uv run quietroom --start 300M --stop 470M --bin 25k

# Show why each suspect scored what it did
uv run quietroom --start 300M --stop 470M --bin 25k -v

# Tune sensitivity: lower -k flags weaker changes; gains are HackRF LNA/VGA
uv run quietroom --start 2.4G --stop 2.5G --bin 100k -k 3 --lna 24 --vga 30

# Outside the US, use the matching band catalog; require a suspect to show up
# in at least 3 of 5 live sweeps before reporting it
uv run quietroom --region eu --live-sweeps 5 --min-hits 3

# Audio-correlation test on a suspect: plays a chirp in the room and checks
# whether the emitter's envelope follows it
uv run quietroom --investigate 308M
```

Example (demo) output:

```
SCORE    FREQ (MHz)  BAND                      REASONS
   86       308.000  unknown                   not in any known band, narrowband carrier, near-field strong signal, in common analog bug band, persistent: seen in 3/3 sweeps
                                               score: snr=+20 catalog=+30 signatures=+50 persistence=+10 (raw 110)
```

Run `uv run quietroom --help` for every option.

### Headless node (`quietroom-node`)

A TOML-configured daemon for leave-and-monitor deployments (systemd on a Pi,
watchdog, alert outbox, optional fleet uplink). Start from an example config:

```
cp config.example.toml /tmp/node.toml
# edit segments, store path, and optional [alerts] / [fleet]
uv run quietroom-node --check-config --config /tmp/node.toml
uv run quietroom-node --config /tmp/node.toml --demo   # no radio
# uv run quietroom-node --config /tmp/node.toml        # live radio
```

`SIGTERM` / `SIGINT` stop the node cleanly (the unit sets `TimeoutStopSec=60`).
Operator commands (`--rebaseline`, `--ack`, `--promote-anchor`) and the alert
outbox CLI are documented in `quietroom-node --help` and
[`packaging/baseline-operations.md`](packaging/baseline-operations.md).

### Central collector (`quietroom-central`)

Ingests node heartbeats and events over mTLS (a shared bearer token is a
deprecated fallback). This is a JSON API (`GET /api/v1/nodes`,
`GET /api/v1/events`, `/healthz`), not a dashboard. Setup, certificate
issuance, and the legacy-token removal plan (0.5.0, not before 2027-04-01)
are in [`packaging/fleet-mtls.md`](packaging/fleet-mtls.md).

### Notes

- `hackrf_sweep` works in whole MHz, so sweep edges are rounded outward to the
  nearest MHz.
- `--bin` defaults to 25 kHz. HackRF's sweep firmware captures the same block
  of samples at every 10 MHz step regardless of bin width, so finer bins cost
  little sweep time; they resolve 12.5/25 kHz NFM bugs as narrowband and lower
  per-bin noise (~16 dB vs 1 MHz). Host-side cost grows with the bin count:
  300-470 MHz at 25 kHz is ~6,800 bins (~4 ms to parse per sweep), but
  1 MHz-6 GHz at 25 kHz is ~240,000 bins (~0.3 s per sweep in Python), so use
  `--bin 1M` for multi-GHz overview sweeps and narrow in from there.
- A suspect that occupies a single coarse bin cannot be proven narrowband;
  rescan with a finer `--bin` around it.
- Scores are a 0-100 sum of: excess over baseline (capped at 20), the
  known-band catalog (+30 unknown, -40 broadcast bands, -10 shared
  ISM/WiFi/cellular bands, 0 for a strong emitter in a shared band),
  bug-signature heuristics, persistence across live sweeps (up to +10), and,
  after `--investigate`, the audio test (+50). That raw total is mapped onto
  0-100 with a saturating curve (`100 * (1 - exp(-raw / 55))`), so strong
  suspects keep distinct, correctly ordered scores instead of all pinning at
  100: ~90 raw is about 80, ~140 raw (audio-confirmed) is about 92. `-v`
  shows the raw total.

## How it works

Quietroom learns a clean RF baseline of an area, then sweeps it live and flags
anything new or unexplained. Each candidate signal is scored by four detectors:

- **Baseline differencing** — what changed versus the clean profile.
- **Known-emitter subtraction** — is it in a known broadcast / WiFi / cellular /
  ISM band, or unexplained?
- **Bug-signature heuristics** — narrowband persistent carrier, near-field
  strength, common covert-transmitter bands.
- **Audio-correlation test** — play a test tone in the room and check whether a
  candidate's signal envelope moves with the sound. A strong tell for a live
  audio bug.

Findings are presented live in a browser (waterfall plus a ranked suspect list)
for a sweep-now session, or as alerts and fleet events from a running node.

## Roadmap

- **Phase 1 (done):** sweep-now room scan with the four-detector scoring engine.
- **Phase 2 (done):** leave-and-monitor mode with new-signal alerting
  (`quietroom-node`) and a central event ingest (`quietroom-central`).
- **Phase 3 (partial):** cross-node zone attribution is in the tree; a physical
  hot/cold RSSI locator is not.

## Hardware

- **HackRF One** (1 MHz to 6 GHz). A wideband antenna and, optionally, a
  bias-tee LNA improve sensitivity.
- **RTL-SDR** (roughly 24 MHz to 1.766 GHz), a narrower, cheaper floor-monitor
  option. It cannot see the 2.4 GHz ISM band or the 1.2 GHz analog-video
  covert band that a HackRF can.

The device layer is pluggable. Nothing in the hardware-free test suite
substitutes for a bench run on a real radio.

## Web UI

A localhost browser interface (live waterfall, ranked suspect table, on-demand
audio investigate):

    uv run quietroom-web            # live radio (HackRF)
    uv run quietroom-web --demo     # no hardware
    uv run quietroom-web --region eu   # EU band catalog (also switchable in the UI)

Then open http://127.0.0.1:8770. It binds localhost only; reach it remotely over
an SSH tunnel or Tailscale, not a public interface.

## License

MIT. See [LICENSE](LICENSE).
