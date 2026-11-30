"""[alerts.email] timeout_s is capped; [fleet] cert_warn_days matches central."""
from __future__ import annotations

import pytest

from quietroom.central import CERT_WARN_DAYS_MAX as CENTRAL_MAX
from quietroom.config import ConfigError, NodeConfig
from quietroom.fleet import CERT_WARN_DAYS_MAX


def _email(**kv):
    d = {
        "node": {"id": "n1"},
        "segments": [{"name": "uhf", "start_hz": 300_000_000, "stop_hz": 301_000_000}],
        "alerts": {
            "email": {
                "host": "smtp.example.com",
                "from": "a@x.test",
                "to": ["b@x.test"],
                **kv,
            }
        },
    }
    return d


def _fleet(**kv):
    return {
        "node": {"id": "n1"},
        "segments": [{"name": "uhf", "start_hz": 300_000_000, "stop_hz": 301_000_000}],
        "store": {"path": "/tmp/q.db"},
        "fleet": {
            "base_url": "https://central.example",
            "cert_file": "/c.crt",
            "key_file": "/c.key",
            "ca_file": "/ca.crt",
            **kv,
        },
    }


def test_email_timeout_default_and_upper_bound():
    cfg = NodeConfig.from_dict(_email())
    assert cfg.email is not None and cfg.email.timeout_s == 10.0
    cfg = NodeConfig.from_dict(_email(timeout_s=30))
    assert cfg.email.timeout_s == 30.0
    with pytest.raises(ConfigError, match="timeout_s"):
        NodeConfig.from_dict(_email(timeout_s=30.1))
    with pytest.raises(ConfigError, match="timeout_s"):
        NodeConfig.from_dict(_email(timeout_s=60))
    with pytest.raises(ConfigError, match="timeout_s"):
        NodeConfig.from_dict(_email(timeout_s=0))


def test_node_cert_warn_days_is_an_integer_from_0_to_365():
    assert CERT_WARN_DAYS_MAX == CENTRAL_MAX == 365
    cfg = NodeConfig.from_dict(_fleet(cert_warn_days=0))
    assert cfg.fleet is not None and cfg.fleet.cert_warn_days == 0
    cfg = NodeConfig.from_dict(_fleet(cert_warn_days=365))
    assert cfg.fleet.cert_warn_days == 365
    with pytest.raises(ConfigError, match="cert_warn_days"):
        NodeConfig.from_dict(_fleet(cert_warn_days=366))
    with pytest.raises(ConfigError, match="cert_warn_days"):
        NodeConfig.from_dict(_fleet(cert_warn_days=-1))
    with pytest.raises(ConfigError, match="cert_warn_days"):
        NodeConfig.from_dict(_fleet(cert_warn_days=1.5))
    with pytest.raises(ConfigError, match="cert_warn_days"):
        NodeConfig.from_dict(_fleet(cert_warn_days=30.0))
    with pytest.raises(ConfigError, match="cert_warn_days"):
        NodeConfig.from_dict(_fleet(cert_warn_days=True))
