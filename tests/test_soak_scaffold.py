import json
import os
import pytest

def test_simulated_soak_completes_and_reports(tmp_path):
    from tools.soak import run_soak
    r=run_soak(ticks=5, out=tmp_path/"soak.json")
    assert r["ticks"]==5 and r["errors"]==0 and r["findings"]>=1
    assert json.loads((tmp_path/"soak.json").read_text())["ticks"]==5

@pytest.mark.skipif(os.environ.get("QUIETROOM_HW")!="1", reason="no SDR hardware attached")
def test_hardware_self_test_probes_and_times_a_sweep():
    """Live radio: more than probe(); a real sweep must be timed."""
    from quietroom.radio.selftest import run_self_test

    report = run_self_test(demo=False)
    assert report.ok
    assert report.device is not None
    assert report.sweep_ms is not None and report.sweep_ms > 0
    assert report.bins >= 2
    assert report.error is None
