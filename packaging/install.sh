#!/bin/bash
# Quietroom node install for Raspberry Pi OS / Debian. Run as root from any
# directory; paths are resolved relative to this script (sudo packaging/install.sh).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "packaging/install.sh must run as root (try: sudo packaging/install.sh)" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

apt-get update
# hackrf: HackRF One tools/library. rtl-sdr: RTL2832U sticks. libportaudio2:
# optional audio-correlation investigate path.
apt-get install -y hackrf rtl-sdr python3 python3-venv python3-pip libportaudio2

id -u quietroom >/dev/null 2>&1 || \
  useradd --system --home /var/lib/quietroom --shell /usr/sbin/nologin quietroom
install -d -o quietroom -g quietroom /var/lib/quietroom
install -d -m 0750 -o root -g quietroom /etc/quietroom
if [ ! -f /etc/quietroom/config.toml ]; then
  install -m 0640 -o root -g quietroom "$ROOT/config.example.toml" /etc/quietroom/config.toml
fi

# The systemd unit loads this file (optional "-"). Secrets never go in config.toml.
if [ ! -f /etc/quietroom/secrets.env ]; then
  umask 027
  cat > /etc/quietroom/secrets.env <<'SECRETS'
# Secrets for quietroom-node. Owner root:quietroom, mode 0640.
# The unit loads this file; it may be absent. Never put these in config.toml.
# QUIETROOM_SMTP_PASSWORD=
# QUIETROOM_WEBHOOK_SECRET=
# QUIETROOM_CENTRAL_TOKEN=
SECRETS
  chown root:quietroom /etc/quietroom/secrets.env
  chmod 0640 /etc/quietroom/secrets.env
fi

python3 -m venv /opt/quietroom-venv
/opt/quietroom-venv/bin/pip install --upgrade pip
/opt/quietroom-venv/bin/pip install "$ROOT"
ln -sf /opt/quietroom-venv/bin/quietroom-node /usr/local/bin/quietroom-node
ln -sf /opt/quietroom-venv/bin/quietroom /usr/local/bin/quietroom

install -m 0644 "$ROOT/packaging/systemd/quietroom-node.service" /etc/systemd/system/
install -m 0644 "$ROOT/packaging/udev/99-quietroom-sdr.rules" /etc/udev/rules.d/
udevadm control --reload-rules
systemctl daemon-reload
systemctl enable quietroom-node

echo "Installed. Next steps are in packaging/pi.md. In short:"
echo "  1. Edit /etc/quietroom/config.toml"
echo "  2. Add secrets to /etc/quietroom/secrets.env if you use email, webhooks, or fleet"
echo "  3. Replug the radio so the udev rule applies, or run: udevadm trigger"
echo "  4. sudo -u quietroom sh -c 'set -a; . /etc/quietroom/secrets.env; exec quietroom-node --config /etc/quietroom/config.toml --check-config'"
echo "  5. After --check-config is clean, start the unit (see packaging/pi.md)"
