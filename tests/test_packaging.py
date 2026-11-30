import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent


def _pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def test_sounddevice_is_an_optional_audio_extra():
    p = _pyproject()
    core = " ".join(p["project"]["dependencies"])
    assert "sounddevice" not in core
    assert any("sounddevice" in d for d in p["project"]["optional-dependencies"]["audio"])


def test_dev_dependency_group_has_test_and_lint_tools():
    group = " ".join(_pyproject()["dependency-groups"]["dev"])
    for tool in ("pytest", "ruff", "mypy"):
        assert tool in group


def test_missing_sounddevice_gives_actionable_error(monkeypatch):
    from quietroom.audio import capture
    monkeypatch.setitem(sys.modules, "sounddevice", None)   # import fails
    with pytest.raises(RuntimeError, match="quietroom\\[audio\\]"):
        capture.play_and_record(np.zeros(10, dtype=np.float32), 8_000)


def test_demo_cli_runs_end_to_end_as_a_subprocess():
    out = subprocess.run([sys.executable, "-m", "quietroom.cli", "--demo"],
                         capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    assert "308.000" in out.stdout


def test_package_version_is_0_4_0():
    """0.4.0 is prepared in-tree; the v0.4.0 tag is not pushed by this change."""
    assert _pyproject()["project"]["version"] == "0.4.0"


def test_readme_describes_the_node_and_central_on_current_main():
    text = (ROOT / "README.md").read_text()
    assert "Alpha (v0.2.x)" not in text
    assert "v0.2.x" not in text
    assert "quietroom-node" in text
    assert "quietroom-central" in text
    assert "RTL-SDR" in text
    assert "packaging/" in text


def test_release_notes_for_0_4_0_exist_and_are_not_a_tag():
    notes = (ROOT / "docs" / "release-notes-0.4.0.md").read_text()
    assert "0.4.0" in notes
    assert "do not tag" in notes.lower() or "after merge" in notes.lower()
    assert "quietroom-node" in notes
    # The previous release, so notes cover the gap.
    assert "0.3.0" in notes
