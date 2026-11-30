# Install a Quietroom node on a Raspberry Pi

This is the operator path for a receive-only floor-monitoring node on
Raspberry Pi OS or Debian, with a HackRF One or an RTL-SDR. It does not
need a radio just to install; `--check-config` and `systemctl start` do.

The install script does **not** start the unit. That is deliberate: start
it only after the config and secrets check clean, and after the radio has
been replugged so the udev rule applies.

## 1. Install

On the Pi, from a clone of this repo:

```sh
sudo packaging/install.sh
```

You can run that from any directory; the script locates the repo from its
own path. It will:

- install `hackrf`, `rtl-sdr`, Python, and PortAudio (for optional
  audio-correlation investigate)
- create the `quietroom` system user and `/var/lib/quietroom`
- install `/etc/quietroom/config.toml` from `config.example.toml` if
  missing (existing files are left alone)
- create `/etc/quietroom/secrets.env` (owner `root:quietroom`, mode
  `0640`) if missing, with commented placeholders
- install `quietroom-node` (and `quietroom`) into `/usr/local/bin`
- install the systemd unit and the udev rules (HackRF and RTL-SDR, group
  `quietroom`)
- `systemctl enable quietroom-node` (starts on the next boot, but not now)

## 2. Configure

Edit `/etc/quietroom/config.toml`. Set the node id, site, floor, and
segments to match the floor you are watching. The store path in the
example (`/var/lib/quietroom/quietroom.db`) is already writable by the
service user.

Secrets go only in `/etc/quietroom/secrets.env`, never in the TOML:

- `QUIETROOM_SMTP_PASSWORD` for `[alerts.email]`
- `QUIETROOM_WEBHOOK_SECRET` for a webhook
- `QUIETROOM_CENTRAL_TOKEN` only if this node still uses the deprecated
  legacy fleet token (`[fleet] auth = "legacy-token"`). Prefer mTLS
  (see `packaging/fleet-mtls.md`).

The unit loads that file automatically (`EnvironmentFile=-...`; the `-`
means a missing file is fine).

## 3. Radio

Plug in the HackRF or RTL-SDR. If it was already plugged in during
install, replug it or run `sudo udevadm trigger` so the `quietroom`
group owns the USB device. The rule is
`packaging/udev/99-quietroom-sdr.rules`.

## 4. Check, then start

```sh
sudo -u quietroom sh -c 'set -a; . /etc/quietroom/secrets.env; exec \
  quietroom-node --config /etc/quietroom/config.toml --check-config'
sudo systemctl start quietroom-node
sudo systemctl status quietroom-node
```

`--check-config` must exit 0 before you start the unit. An invalid
config exits 2 and systemd will not restart the service
(`RestartPreventExitStatus=2`).

Logs: `journalctl -u quietroom-node -f`.

## 5. A first sweep without a radio

`quietroom --demo` and `quietroom-node --config /etc/quietroom/config.toml --demo --once`
exercise the pipeline with a synthetic 308 MHz plant and do not need a
HackRF or RTL-SDR.

## Hardening and fleet

Sandboxing, outboxes, and stop behaviour: `packaging/hardening.md`.
Issuing a node certificate for central: `packaging/fleet-mtls.md`.
