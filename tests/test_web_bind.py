"""Host-header parsing used by the web UI and the central operator view."""
from quietroom.web.bind import LOOPBACK_HOSTS, http_host_name, is_loopback


def test_http_host_name_strips_the_port_but_keeps_ipv6():
    assert http_host_name("127.0.0.1") == "127.0.0.1"
    assert http_host_name("127.0.0.1:8080") == "127.0.0.1"
    assert http_host_name("localhost:8443") == "localhost"
    assert http_host_name("::1") == "::1"
    assert http_host_name("[::1]") == "::1"
    assert http_host_name("[::1]:8443") == "::1"
    assert http_host_name("  [::1]:8443  ") == "::1"
    for host in LOOPBACK_HOSTS:
        assert is_loopback(host)
        assert is_loopback(http_host_name(f"[{host}]" if ":" in host else host))
