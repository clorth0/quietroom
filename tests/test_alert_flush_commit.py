"""A crash mid-flush must not re-send alerts that already went out.

The alert outbox used to commit only at the end of flush(), so a SIGKILL
during a batch rolled back every DELETE and retried already-delivered
rows (at-least-once, but a full-batch duplicate). Fleet already commits
per attempt; this matches that.
"""
from __future__ import annotations

import pytest

from quietroom.alerts import Outbox

ROUNDS = 40


class Crash(Exception):
    """Stand-in for SIGKILL: flush does not catch this, the process just dies."""


def _box(tmp_path, n, name="o.db", **kw):
    box = Outbox(tmp_path / name, channel="webhook", **kw)
    for i in range(n):
        box.add({"i": i})
    return box


def _crash_after(box, n_ok):
    """Wrap _attempt so the process 'dies' after n_ok successful deliveries."""
    real = box._attempt
    seen = {"ok": 0}

    def wrapped(send, row, now):
        ok = real(send, row, now)
        if ok:
            seen["ok"] += 1
            if seen["ok"] >= n_ok:
                raise Crash("simulated SIGKILL mid-flush")
        return ok

    box._attempt = wrapped
    return seen


def test_a_kill_mid_flush_does_not_resend_already_delivered_alerts(tmp_path):
    path = tmp_path / "o.db"
    box = _box(tmp_path, 5)
    sent: list[int] = []
    _crash_after(box, 2)
    with pytest.raises(Crash):
        box.flush(lambda p: sent.append(p["i"]))
    assert sent == [0, 1]
    box.close()

    again: list[int] = []
    box2 = Outbox(path, channel="webhook")
    assert box2.flush(again.append) == 3
    assert [p["i"] for p in again] == [2, 3, 4]
    assert box2.pending() == 0
    box2.close()


def test_a_kill_after_a_failed_attempt_keeps_the_backoff(tmp_path):
    path = tmp_path / "o.db"
    box = Outbox(path, channel="webhook", backoff_s=60.0, max_backoff_s=60.0)
    for i in range(3):
        box.add({"i": i})
    real = box._attempt

    def crash_after_fail(send, row, now):
        ok = real(send, row, now)
        if not ok:
            raise Crash("simulated SIGKILL after recording the failure")
        return ok

    box._attempt = crash_after_fail

    def down(p):
        raise OSError("relay down")

    with pytest.raises(Crash):
        box.flush(down)
    box.close()

    calls: list = []
    box2 = Outbox(path, channel="webhook", backoff_s=60.0, max_backoff_s=60.0)
    assert box2.flush(calls.append) == 0
    assert calls == []
    # The failure was recorded: attempts advanced, not retried immediately.
    row = box2.db.execute(
        "SELECT attempts, last_error FROM outbox WHERE channel=? ORDER BY id",
        ("webhook",),
    ).fetchone()
    assert row[0] == 1 and "relay down" in (row[1] or "")
    box2.close()


def test_a_kill_after_parking_stale_rows_keeps_them_parked(tmp_path):
    path = tmp_path / "o.db"
    t = [100.0]
    box = Outbox(path, channel="webhook", clock=lambda: t[0], max_age_s=10)
    box.add({"i": 0})
    t[0] = 200.0
    box.add({"i": 1})

    def crash_on_send(send, row, now):
        raise Crash("simulated SIGKILL after stale rows were parked")

    box._attempt = crash_on_send
    with pytest.raises(Crash):
        box.flush(lambda p: None)
    box.close()

    box2 = Outbox(path, channel="webhook", clock=lambda: t[0], max_age_s=10)
    assert box2.parked() == 1
    sent: list = []
    # Only the fresh row is still due; the stale one must stay parked.
    assert box2.flush(sent.append) == 1
    assert sent == [{"i": 1}]
    assert box2.parked() == 1 and box2.pending() == 0
    box2.close()


def test_crash_mid_flush_is_stable_across_forty_rounds(tmp_path):
    """40 reopen rounds: already-delivered rows stay gone, the rest drain."""
    for r in range(ROUNDS):
        path = tmp_path / f"r{r}.db"
        box = Outbox(path, channel="webhook")
        for i in range(5):
            box.add({"i": i})
        _crash_after(box, 2)
        with pytest.raises(Crash):
            box.flush(lambda p: None)
        box.close()
        left: list = []
        box2 = Outbox(path, channel="webhook")
        box2.flush(left.append)
        assert [p["i"] for p in left] == [2, 3, 4], f"round {r}: {left}"
        assert box2.pending() == 0, r
        box2.close()
