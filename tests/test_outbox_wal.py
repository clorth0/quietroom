"""Alert and fleet outboxes open in WAL so ``--outbox list`` can run during a flush.

The production case is two connections (the daemon flushing, and
``quietroom-node --outbox list`` in another process). The list helper opens
its own connection; the flush holds its writer on a single thread. Without
WAL, a writer holding a transaction can block that reader for the helper's
busy timeout (30 s). The alert outbox on this branch still commits at the
end of ``flush`` (mid-flush commit is a separate PR), so the proof is
strongest there.
"""
from __future__ import annotations

import sqlite3
import threading
import time

from quietroom.alerts import Outbox, outbox_rows
from quietroom.fleet import FleetClient, fleet_outbox_rows

ROUNDS = 40
# Without WAL a writer holding a transaction can block readers for the
# helper's busy_timeout (30 s). WAL must keep list well inside this.
LIST_DEADLINE_S = 2.0


def test_alert_and_fleet_outboxes_use_wal(tmp_path):
    Outbox(tmp_path / "alerts").close()
    FleetClient(
        "https://central.example",
        token="tok1234567890123",
        sender=lambda *a, **k: None,
        outbox_path=tmp_path / "fleet",
    ).close()
    for path in (tmp_path / "alerts", tmp_path / "fleet"):
        db = sqlite3.connect(path)
        try:
            assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal", path
        finally:
            db.close()


def test_outbox_list_during_an_alert_flush_does_not_block(tmp_path):
    path = tmp_path / "alerts"
    started, release = threading.Event(), threading.Event()

    def send(_payload):
        started.set()
        assert release.wait(10)

    def worker():
        box = Outbox(path, channel="webhook")
        for i in range(3):
            box.add({"i": i})
        box.flush(send)
        box.close()

    t = threading.Thread(target=worker)
    t.start()
    assert started.wait(5)
    t0 = time.monotonic()
    rows = outbox_rows(path, channel="webhook")
    elapsed = time.monotonic() - t0
    assert elapsed < LIST_DEADLINE_S, f"--outbox list blocked for {elapsed:.2f}s"
    assert len(rows) == 3
    release.set()
    t.join(5)
    assert not t.is_alive()


def test_outbox_list_during_a_fleet_flush_does_not_block(tmp_path):
    path = tmp_path / "fleet"
    started, release = threading.Event(), threading.Event()
    gate = {"deliver": False}

    def sender(_url, _body, _headers):
        if not gate["deliver"]:
            raise RuntimeError("central down; queue it")
        started.set()
        assert release.wait(10)

    def worker():
        client = FleetClient(
            "https://central.example",
            token="tok1234567890123",
            sender=sender,
            outbox_path=path,
        )
        client.send_events("n1", [{"type": "sweep", "findings": []}])
        gate["deliver"] = True
        client.flush()
        client.close()

    t = threading.Thread(target=worker)
    t.start()
    assert started.wait(5)
    t0 = time.monotonic()
    rows = fleet_outbox_rows(path)
    elapsed = time.monotonic() - t0
    assert elapsed < LIST_DEADLINE_S, f"fleet --outbox list blocked for {elapsed:.2f}s"
    assert len(rows) == 1
    release.set()
    t.join(5)
    assert not t.is_alive()


def test_list_during_flush_is_stable_across_forty_rounds(tmp_path):
    for r in range(ROUNDS):
        path = tmp_path / f"a{r}"
        started, release = threading.Event(), threading.Event()

        def send(_payload, started=started, release=release):
            started.set()
            assert release.wait(10)

        def worker(path=path, send=send, i=r):
            box = Outbox(path, channel="webhook")
            box.add({"i": i})
            box.flush(send)
            box.close()

        t = threading.Thread(target=worker)
        t.start()
        assert started.wait(5), r
        t0 = time.monotonic()
        rows = outbox_rows(path, channel="webhook")
        elapsed = time.monotonic() - t0
        assert elapsed < LIST_DEADLINE_S, f"round {r}: blocked {elapsed:.2f}s"
        assert len(rows) == 1, r
        release.set()
        t.join(5)
        assert not t.is_alive(), r
