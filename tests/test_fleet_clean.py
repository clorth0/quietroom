"""0.5.0 legacy-token checklist, a louder use warning, and the fleet-is-clean check.

Nothing is removed: the shared token still works. These tests pin the
operator path that must finish before 0.5.0 may delete it (not before
2027-04-01).
"""
from __future__ import annotations

from quietroom.central import create_central_app
from quietroom.fleet import (
    LEGACY_TOKEN_REMOVAL,
    NodeIdentity,
    heartbeat_payload,
)

TOK = "legacy-token-0123456789"


def _hb(node="n1"):
    return heartbeat_payload(NodeIdentity(node), {}, 1.0)


def test_the_checklist_names_0_5_0_and_is_not_a_removal():
    from quietroom.fleet import LEGACY_TOKEN_CHECKLIST

    assert LEGACY_TOKEN_CHECKLIST
    text = " ".join(LEGACY_TOKEN_CHECKLIST)
    assert "0.5.0" in text or "0.5.0" in LEGACY_TOKEN_REMOVAL
    assert "2027-04-01" in LEGACY_TOKEN_REMOVAL
    # The checklist is a gate, not a deletion of the token.
    assert not any("delete the token now" in s.lower() for s in LEGACY_TOKEN_CHECKLIST)
    assert any("fleet_clean" in s for s in LEGACY_TOKEN_CHECKLIST)
    assert any("QUIETROOM_CENTRAL_TOKEN" in s for s in LEGACY_TOKEN_CHECKLIST)


def test_the_docs_carry_the_checklist_and_the_clean_check():
    from pathlib import Path

    from quietroom.fleet import LEGACY_TOKEN_CHECKLIST

    doc = (Path(__file__).parents[1] / "packaging" / "fleet-mtls.md").read_text()
    assert "0.5.0 removal checklist" in doc
    assert "/healthz.fleet_clean" in doc
    assert "Remove QUIETROOM_CENTRAL_TOKEN" in doc
    assert "--allow-legacy-token" in doc
    for step in LEGACY_TOKEN_CHECKLIST:
        assert step in doc, step


def test_fleet_clean_report_combinations():
    from quietroom.central import fleet_clean_report

    empty = fleet_clean_report([], legacy_token_writes=0, allow_legacy_token=False)
    assert empty["clean"] is True
    assert empty["legacy_token_nodes"] == 0
    assert empty["legacy_token_in_use"] is False
    assert empty["reasons"] == []

    still_allowed = fleet_clean_report([], legacy_token_writes=0, allow_legacy_token=True)
    assert still_allowed["clean"] is False
    assert still_allowed["legacy_token_allowed"] is True
    assert any("allow-legacy-token" in r for r in still_allowed["reasons"])

    writes = fleet_clean_report(
        [{"node_id": "n1", "auth": "mtls"}],
        legacy_token_writes=3,
        allow_legacy_token=False,
    )
    assert writes["clean"] is False
    assert writes["legacy_token_in_use"] is True
    assert writes["legacy_token_writes"] == 3

    leftover = fleet_clean_report(
        [
            {"node_id": "n1", "auth": "mtls"},
            {"node_id": "old", "auth": "legacy-token"},
        ],
        legacy_token_writes=0,
        allow_legacy_token=False,
    )
    assert leftover["clean"] is False
    assert leftover["legacy_token_nodes"] == 1
    assert any("old" in r for r in leftover["reasons"])

    mtls_only = fleet_clean_report(
        [{"node_id": "n1", "auth": "mtls"}],
        legacy_token_writes=0,
        allow_legacy_token=False,
    )
    assert mtls_only["clean"] is True


def test_healthz_fleet_clean_is_false_while_the_legacy_token_is_allowed():
    app = create_central_app(TOK, require_client_cert=True)
    h = app.test_client().get("/healthz").get_json()
    assert h["legacy_token_allowed"] is True
    assert h["legacy_token_in_use"] is False
    assert h["legacy_token_writes"] == 0
    assert h["legacy_token_nodes"] == 0
    assert h["fleet_clean"] is False  # the flag is still on


def test_healthz_fleet_clean_is_false_after_a_legacy_write_and_names_the_node():
    app = create_central_app(TOK, require_client_cert=True)
    c = app.test_client()
    r = c.post("/api/v1/heartbeat", json=_hb("n1"), headers={"Authorization": f"Bearer {TOK}"})
    assert r.status_code == 200
    h = c.get("/healthz").get_json()
    assert h["legacy_token_writes"] == 1
    assert h["legacy_token_in_use"] is True
    assert h["legacy_token_nodes"] == 1
    assert h["fleet_clean"] is False


def test_healthz_fleet_clean_is_true_only_for_an_mtls_only_fleet_with_the_token_off():
    from quietroom.central import PEER_CERT_ENVIRON

    u = "6f1c2a52-6a0e-4c35-9a53-0b8a3a6f5e01"
    app = create_central_app(None, require_client_cert=True)
    c = app.test_client()
    r = c.post(
        "/api/v1/heartbeat",
        json={**_hb("n1"), "node_uuid": u},
        environ_base={PEER_CERT_ENVIRON: {"subjectAltName": (("URI", f"urn:uuid:{u}"),)}},
    )
    assert r.status_code == 200
    h = c.get("/healthz").get_json()
    assert h["legacy_token_allowed"] is False
    assert h["legacy_token_writes"] == 0
    assert h["legacy_token_in_use"] is False
    assert h["legacy_token_nodes"] == 0
    assert h["fleet_clean"] is True


def test_accepted_legacy_write_warns_on_stderr(capsys):
    app = create_central_app(TOK, require_client_cert=True)
    r = app.test_client().post(
        "/api/v1/heartbeat", json=_hb("n1"), headers={"Authorization": f"Bearer {TOK}"}
    )
    assert r.status_code == 200
    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "legacy-token" in err
    assert "n1" in err
    assert LEGACY_TOKEN_REMOVAL in err
    assert TOK not in err


def test_mtls_writes_do_not_emit_the_legacy_use_warning(capsys):
    from quietroom.central import PEER_CERT_ENVIRON

    u = "6f1c2a52-6a0e-4c35-9a53-0b8a3a6f5e01"
    app = create_central_app(TOK, require_client_cert=True)
    r = app.test_client().post(
        "/api/v1/heartbeat",
        json={**_hb("n1"), "node_uuid": u},
        environ_base={PEER_CERT_ENVIRON: {"subjectAltName": (("URI", f"urn:uuid:{u}"),)}},
    )
    assert r.status_code == 200
    err = capsys.readouterr().err
    assert "accepted legacy-token" not in err
    h = app.test_client().get("/healthz").get_json()
    assert h["legacy_token_writes"] == 0
