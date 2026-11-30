"""Pi node packaging: install.sh is relocatable, installs RTL-SDR, and sets up secrets."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "packaging" / "install.sh"
UDEV = ROOT / "packaging" / "udev" / "99-quietroom-sdr.rules"
PI = ROOT / "packaging" / "pi.md"


def test_install_script_is_valid_bash():
    subprocess.run(["bash", "-n", str(INSTALL)], check=True)


def test_install_script_resolves_the_repo_from_its_own_path():
    text = INSTALL.read_text()
    assert "dirname" in text and "pwd" in text
    # Must not assume the caller cd'd to the repo root.
    assert "pip install ." not in text
    assert 'pip install "$ROOT"' in text
    assert "$ROOT/config.example.toml" in text
    assert "$ROOT/packaging/systemd/quietroom-node.service" in text
    assert "$ROOT/packaging/udev/99-quietroom-sdr.rules" in text


def test_install_script_requires_root():
    text = INSTALL.read_text()
    # Not the useradd `id -u quietroom` probe: this must refuse a non-root caller.
    assert "$(id -u)" in text and "-ne 0" in text


def test_install_script_installs_hackrf_and_rtl_sdr():
    text = INSTALL.read_text()
    assert "hackrf" in text
    assert "rtl-sdr" in text
    assert "libportaudio2" in text
    rules = UDEV.read_text().lower()
    assert "1d50" in rules and "0bda" in rules


def test_install_script_creates_a_secrets_env_and_does_not_start_the_unit():
    text = INSTALL.read_text()
    assert "/etc/quietroom/secrets.env" in text
    assert "0640" in text
    assert "root:quietroom" in text
    # enable for next boot, but leave start to the operator after --check-config
    assert "systemctl enable quietroom-node" in text
    assert "systemctl start" not in text


def test_install_script_tells_the_operator_to_check_config():
    text = INSTALL.read_text()
    assert "--check-config" in text
    assert "packaging/pi.md" in text


def test_pi_guide_covers_the_install_path():
    text = PI.read_text()
    for needle in (
        "install.sh",
        "secrets.env",
        "RTL-SDR",
        "HackRF",
        "--check-config",
        "systemctl start quietroom-node",
        "/etc/quietroom/config.toml",
    ):
        assert needle in text, needle
