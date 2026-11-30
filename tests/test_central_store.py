"""Central SQLite store: a restart must keep heartbeats and events."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

import pytest
from werkzeug.serving import make_server

from quietroom.central import create_central_app
from quietroom.centralstore import CentralStore, DEFAULT_MAX_EVENTS


READ = "operator-read-token"


def _auth():
    return {"Authorization": f"Bearer {READ}"}


def test_store_roundtrip_survives_reopen(tmp_path):
    path = tmp_path / "central.db"
    s = CentralStore(path)
    s.upsert_node(
        "n1",
        {"node_id": "lab", "timestamp": 100.0, "auth": "mtls"},
        cert_not_after=200.0,
    )
    s.add_events(
        [{"node_id": "lab", "type": "sweep", "findings": [{"freq_hz": 308e6, "score": 80}]}]
    )
    s.close()
    s2 = CentralStore(path)
    nodes = s2.list_nodes()
    assert len(nodes) == 1
    key, rec, cert = nodes[0]
    assert key == "n1" and rec["node_id"] == "lab" and cert == 200.0
    ev = s2.list_events()
    assert len(ev) == 1 and ev[0]["type"] == "sweep"
    s2.close()


def test_app_restart_keeps_heartbeats_and_events(tmp_path):
    path = tmp_path / "c.db"
    app = create_central_app("tok1234567890123", store=CentralStore(path))
    c = app.test_client()
    h = c.post(
        "/api/v1/heartbeat",
        json={"node_id": "lab", "timestamp": 1_700_000_000, "alert_parked": {"email": 2}},
        headers={"Authorization": "Bearer tok1234567890123"},
    )
    assert h.status_code == 200
    e = c.post(
        "/api/v1/events",
        json={"node_id": "lab", "events": [{"type": "sweep", "findings": [{"freq_hz": 308e6}]}]},
        headers={"Authorization": "Bearer tok1234567890123"},
    )
    assert e.status_code == 200

    app2 = create_central_app(
        require_client_cert=True, read_token=READ, store=CentralStore(path)
    )
    c2 = app2.test_client()
    r = c2.get("/api/v1/nodes", headers=_auth())
    assert r.status_code == 200, r.data
    nodes = r.get_json()["nodes"]
    assert any(n.get("node_id") == "lab" for n in nodes)
    ev = c2.get("/api/v1/events", headers=_auth()).get_json()["events"]
    assert ev and ev[0]["type"] == "sweep"
    hz = c2.get("/healthz").get_json()
    assert hz["nodes"] == 1 and hz["events"] == 1


def test_max_events_drops_the_oldest(tmp_path):
    s = CentralStore(tmp_path / "c.db", max_events=3)
    s.add_events([{"i": 1}, {"i": 2}, {"i": 3}, {"i": 4}])
    ev = s.list_events()
    assert [e["i"] for e in ev] == [2, 3, 4]
    assert s.event_count() == 3
    assert DEFAULT_MAX_EVENTS >= 1000


def test_without_a_store_the_app_still_works_in_memory():
    # Existing unit tests rely on this; production main() always passes a store.
    app = create_central_app("tok1234567890123")
    c = app.test_client()
    assert c.post(
        "/api/v1/heartbeat",
        json={"node_id": "x", "timestamp": time.time()},
        headers={"Authorization": "Bearer tok1234567890123"},
    ).status_code == 200
    assert "x" in app.central_nodes


def test_invalid_max_events_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="max_events"):
        CentralStore(tmp_path / "c.db", max_events=0)


ROUNDS = 40
WORKERS = 8


def test_concurrent_heartbeats_and_reads_keep_every_node(tmp_path):
    """The threaded central listener shares one store; 40 rounds must not drop a node."""
    path = tmp_path / "c.db"
    token = "tok1234567890123"
    app = create_central_app(token, store=CentralStore(path))
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        errors: list[BaseException] = []
        lock = threading.Lock()

        def post(i: int, r: int) -> None:
            req = urllib.request.Request(
                f"{base}/api/v1/heartbeat",
                data=json.dumps(
                    {"node_id": f"n{i}", "timestamp": 1_700_000_000 + r, "round": r}
                ).encode(),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    assert resp.status == 200
            except BaseException as e:  # noqa: BLE001 - collected below
                with lock:
                    errors.append(e)

        def read() -> None:
            req = urllib.request.Request(
                f"{base}/api/v1/nodes",
                headers={"Authorization": f"Bearer {token}"},
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    assert resp.status == 200
                    json.loads(resp.read())
                with urllib.request.urlopen(
                    urllib.request.Request(f"{base}/healthz"), timeout=10
                ) as resp:
                    assert resp.status == 200
            except BaseException as e:  # noqa: BLE001 - collected below
                with lock:
                    errors.append(e)

        for r in range(ROUNDS):
            writers = [
                threading.Thread(target=post, args=(i, r)) for i in range(WORKERS)
            ]
            readers = [threading.Thread(target=read) for _ in range(4)]
            for t in writers + readers:
                t.start()
            for t in writers + readers:
                t.join()
        assert errors == [], errors[:5]
        req = urllib.request.Request(
            f"{base}/api/v1/nodes",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            nodes = json.loads(resp.read())["nodes"]
        ids = {n["node_id"] for n in nodes}
        assert ids == {f"n{i}" for i in range(WORKERS)}
        # last write of each node survived
        latest = {n["node_id"]: n.get("round") for n in nodes}
        assert all(v == ROUNDS - 1 for v in latest.values()), latest
    finally:
        srv.shutdown()
        thread.join(timeout=5)
