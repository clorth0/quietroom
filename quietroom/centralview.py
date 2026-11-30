"""Read-only HTML operator view for quietroom-central."""
from __future__ import annotations

import html
from typing import Any

VIEW_COOKIE = "quietroom_central_read"

_FORM = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Quietroom fleet — sign in</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
</head><body>
<h1>Quietroom fleet</h1>
<p>This view is read-only. Paste the operator read token to continue.</p>
<form method="post" action="/session">
  <label>Token <input type="password" name="token" required autocomplete="current-password"></label>
  <button type="submit">Open</button>
</form>
</body></html>
"""


def token_form() -> str:
    return _FORM


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _parked_total(rec: dict[str, Any]) -> int:
    parked = rec.get("alert_parked") or {}
    if isinstance(parked, dict):
        total = 0
        for v in parked.values():
            try:
                total += int(v)
            except (TypeError, ValueError):
                continue
        return total
    try:
        return int(parked)
    except (TypeError, ValueError):
        return 0


def _last_finding(events: list[dict[str, Any]], node_id: object) -> dict[str, Any] | None:
    last = None
    for e in events:
        if e.get("node_id") != node_id:
            continue
        findings = e.get("findings") or []
        if not findings:
            continue
        last = {
            "segment": e.get("segment"),
            "finding": findings[0],
            "timestamp": e.get("timestamp"),
        }
    return last


def render_view(
    *,
    nodes: list[dict[str, Any]],
    events: list[dict[str, Any]],
    now: float,
    stale_after_s: float,
    cert_of,
    revoked: frozenset[str],
    legacy_token_writes: int,
    warn_s: float,
) -> str:
    """Server-rendered fleet page: live/stale, last finding, cert, parked, auth."""
    rows = []
    live = stale = expiring = 0
    for n in nodes:
        key = n.get("node_uuid") or n.get("node_id") or ""
        ts = float(n.get("timestamp") or 0)
        is_stale = (now - ts) > stale_after_s
        if is_stale:
            stale += 1
            status = "stale"
        else:
            live += 1
            status = "live"
        cert = n.get("cert") or cert_of(str(key), now)
        cert_txt = ""
        if cert:
            if cert.get("expired"):
                cert_txt = f"EXPIRED {cert.get('not_after', '')}"
                expiring += 1
            elif cert.get("expiring"):
                cert_txt = f"expiring {cert.get('not_after', '')}"
                expiring += 1
            else:
                cert_txt = f"ok {cert.get('not_after', '')}"
        parked = _parked_total(n)
        found = _last_finding(events, n.get("node_id"))
        if found:
            f = found["finding"]
            freq = f.get("freq_hz")
            mhz = f"{freq / 1e6:.3f} MHz" if isinstance(freq, (int, float)) else ""
            finding_txt = f"{mhz} score={f.get('score', '')} ({found.get('segment') or ''})"
        else:
            finding_txt = ""
        auth = n.get("auth") or ""
        rows.append(
            "<tr>"
            f"<td>{_esc(n.get('node_id'))}</td>"
            f"<td>{_esc(n.get('node_uuid'))}</td>"
            f"<td>{_esc(status)}</td>"
            f"<td>{_esc(auth)}</td>"
            f"<td>{_esc(n.get('site'))} {_esc(n.get('floor'))}</td>"
            f"<td>{_esc(finding_txt)}</td>"
            f"<td>{parked} parked</td>"
            f"<td>{_esc(cert_txt)}</td>"
            f"<td>{'revoked' if key in revoked else ''}</td>"
            "</tr>"
        )
    body_rows = "\n".join(rows) or '<tr><td colspan="9">No nodes yet.</td></tr>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Quietroom fleet</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
</head><body>
<h1>Quietroom fleet</h1>
<p>Read-only view. {live} live, {stale} stale, {expiring} certificates expiring or expired,
{legacy_token_writes} legacy-token writes this process, {len(events)} stored events.</p>
<table>
<thead><tr>
<th>node</th><th>uuid</th><th>status</th><th>auth</th><th>site</th>
<th>last finding</th><th>alerts</th><th>certificate</th><th></th>
</tr></thead>
<tbody>
{body_rows}
</tbody>
</table>
</body></html>
"""
