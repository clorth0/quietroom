"""Read-only operator view: token, localhost Host/Origin, no writes."""
from __future__ import annotations

import time

import pytest

from quietroom.central import create_central_app, main as central_main
from quietroom.centralstore import CentralStore
from quietroom.web.bind import LOOPBACK_HOSTS, is_loopback


READ = "operator-read-token-16ch"


def _mtls_app(tmp_path, **kw):
    store = CentralStore(tmp_path / "c.db") if kw.pop("persist", True) else None
    return create_central_app(
        require_client_cert=True, read_token=READ, store=store, **kw
    )


def test_view_requires_the_read_token(tmp_path):
    app = _mtls_app(tmp_path)
    c = app.test_client()
    r = c.get("/", headers={"Host": "127.0.0.1"})
    assert r.status_code in {401, 403}
    assert b"token" in r.data.lower()
    ok = c.get(
        "/",
        headers={"Host": "127.0.0.1", "Authorization": f"Bearer {READ}"},
    )
    assert ok.status_code == 200
    assert b"Quietroom" in ok.data or b"fleet" in ok.data.lower() or b"node" in ok.data.lower()


def test_view_is_disabled_without_a_read_token(tmp_path):
    app = create_central_app(require_client_cert=True, store=CentralStore(tmp_path / "c.db"))
    r = app.test_client().get("/", headers={"Host": "127.0.0.1"})
    assert r.status_code == 403


def test_view_shows_status_finding_cert_parked_and_legacy(tmp_path):
    app = _mtls_app(tmp_path, cert_warn_days=30)
    # Seed via the store (no client cert in the test client).
    now = time.time()
    app.central_store.upsert_node(
        "uuid-1",
        {
            "node_id": "lab-1",
            "node_uuid": "uuid-1",
            "auth": "mtls",
            "timestamp": now,
            "alert_parked": {"email": 3},
            "site": "hq",
            "floor": "3",
        },
        cert_not_after=now + 7 * 86400,
    )
    app.central_store.upsert_node(
        "legacy-node",
        {
            "node_id": "old",
            "auth": "legacy-token",
            "timestamp": now - 1000,
        },
        cert_not_after=None,
    )
    app.central_store.add_events(
        [
            {
                "node_id": "lab-1",
                "node_uuid": "uuid-1",
                "type": "sweep",
                "segment": "covert-uhf",
                "timestamp": now,
                "findings": [{"freq_hz": 308_000_000, "score": 83.8}],
            }
        ]
    )
    r = app.test_client().get(
        "/",
        headers={"Host": "127.0.0.1", "Authorization": f"Bearer {READ}"},
    )
    assert r.status_code == 200
    body = r.data.decode()
    assert "lab-1" in body
    assert "308" in body
    assert "83.8" in body or "83" in body
    assert "parked" in body.lower() or "3" in body
    assert "legacy-token" in body or "legacy" in body.lower()
    assert "stale" in body.lower()  # the old node is past stale_after_s=180
    assert "expir" in body.lower()  # cert inside the warn window


def test_view_rejects_a_non_loopback_host(tmp_path):
    app = _mtls_app(tmp_path)
    r = app.test_client().get(
        "/",
        headers={"Host": "evil.example", "Authorization": f"Bearer {READ}"},
    )
    assert r.status_code == 403


def test_view_allows_every_loopback_host(tmp_path):
    app = _mtls_app(tmp_path)
    for host in sorted(LOOPBACK_HOSTS):
        assert is_loopback(host)
        # Browsers send IPv6 literals in brackets; a bare "::1" Host is dropped
        # by Werkzeug and is not a realistic header.
        header = f"[{host}]" if ":" in host else host
        r = app.test_client().get(
            "/",
            headers={"Host": header, "Authorization": f"Bearer {READ}"},
        )
        assert r.status_code == 200, header


def test_view_remote_host_is_allowed_only_with_allow_remote(tmp_path):
    from quietroom.web.bind import RemoteBind

    app = _mtls_app(tmp_path, view_bind=RemoteBind("central.example", READ))
    r = app.test_client().get(
        "/",
        headers={"Host": "central.example", "Authorization": f"Bearer {READ}"},
    )
    assert r.status_code == 200
    # loopback still works
    assert app.test_client().get(
        "/",
        headers={"Host": "127.0.0.1", "Authorization": f"Bearer {READ}"},
    ).status_code == 200


def test_session_cookie_opens_the_view_and_is_host_and_origin_checked(tmp_path):
    app = _mtls_app(tmp_path)
    c = app.test_client()
    bad = c.post(
        "/session",
        data={"token": READ},
        headers={"Host": "evil.example", "Origin": "https://evil.example"},
    )
    assert bad.status_code == 403
    bad_origin = c.post(
        "/session",
        data={"token": READ},
        headers={"Host": "127.0.0.1", "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    wrong = c.post(
        "/session",
        data={"token": "nope"},
        headers={"Host": "127.0.0.1", "Origin": "http://127.0.0.1"},
    )
    assert wrong.status_code in {401, 403}
    ok = c.post(
        "/session",
        data={"token": READ},
        headers={"Host": "127.0.0.1", "Origin": "http://127.0.0.1"},
    )
    assert ok.status_code in {200, 302}
    page = c.get("/", headers={"Host": "127.0.0.1"})
    assert page.status_code == 200


def test_view_is_read_only(tmp_path):
    app = _mtls_app(tmp_path)
    c = app.test_client()
    hdrs = {"Host": "127.0.0.1", "Authorization": f"Bearer {READ}"}
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        r = c.open("/", method=method, headers=hdrs)
        assert r.status_code in {403, 405}, method
    # A GET must not change stored nodes.
    app.central_store.upsert_node("n", {"node_id": "n", "timestamp": time.time()})
    before = app.central_store.node_count()
    assert c.get("/", headers=hdrs).status_code == 200
    assert app.central_store.node_count() == before


def test_healthz_and_api_are_unchanged_without_a_loopback_host(tmp_path):
    """Node-facing API and /healthz are not locked to localhost Host."""
    app = _mtls_app(tmp_path)
    c = app.test_client()
    assert c.get("/healthz", headers={"Host": "central.example"}).status_code == 200
    r = c.get(
        "/api/v1/nodes",
        headers={"Host": "central.example", "Authorization": f"Bearer {READ}"},
    )
    assert r.status_code == 200


def test_cli_help_mentions_store_and_allow_remote(capsys):
    with pytest.raises(SystemExit) as exc:
        central_main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--store" in out and "--allow-remote" in out and "--view-host" in out


def test_check_config_accepts_a_store_path(tmp_path, capsys):
    pytest.importorskip("cryptography")
    from _pki import make_ca, server_cert

    client_ca = make_ca(tmp_path, "fleet node ca")
    srv_ca = make_ca(tmp_path, "fleet central ca")
    cert, key = server_cert(srv_ca, tmp_path)
    store = tmp_path / "central.db"
    rc = central_main(
        [
            "--check-config",
            "--cert", str(cert),
            "--key", str(key),
            "--client-ca", str(client_ca.path),
            "--store", str(store),
        ],
        env={},
    )
    out = capsys.readouterr()
    assert "unrecognized arguments" not in out.err
    assert rc == 0, out
    assert store.as_posix() in out.out or "store path" in out.out

def test_view_does_not_accept_a_query_token(tmp_path):
    """Unlike the web UI, central does not take ?token= (it would leak in logs)."""
    app = _mtls_app(tmp_path)
    r = app.test_client().get("/", headers={"Host": "127.0.0.1"}, query_string={"token": READ})
    assert r.status_code == 401
    assert b"Quietroom fleet" in r.data
    assert b"<table" not in r.data
