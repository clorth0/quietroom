"""SQLite persistence for quietroom-central: node heartbeats and ingested events.

A restart of central must not wipe the fleet. The schema is applied through
:func:`quietroom.sqlitedb.open_db`, the same helper the node store uses.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from quietroom.sqlitedb import Schema, open_db

DEFAULT_MAX_EVENTS = 10_000

CENTRAL_SCHEMA = Schema(
    "central",
    statements=(
        "CREATE TABLE IF NOT EXISTS central_nodes("
        "key TEXT PRIMARY KEY, payload TEXT NOT NULL, cert_not_after REAL, updated_at REAL)",
        "CREATE TABLE IF NOT EXISTS central_events("
        "id INTEGER PRIMARY KEY, node_id TEXT, node_uuid TEXT, "
        "payload TEXT NOT NULL, created_at REAL)",
    ),
    wal=True,
)


class CentralStore:
    """One SQLite file holding the central node registry and event log."""

    def __init__(self, path: str | Path, max_events: int = DEFAULT_MAX_EVENTS):
        if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events < 1:
            raise ValueError(f"max_events must be an integer >= 1, got {max_events!r}")
        self.path = Path(path)
        self.max_events = max_events
        self._lock = threading.Lock()
        self.db = open_db(self.path, CENTRAL_SCHEMA, check_same_thread=False)

    def close(self) -> None:
        with self._lock:
            self.db.close()

    def upsert_node(
        self, key: str, rec: dict[str, Any], cert_not_after: float | None = None
    ) -> None:
        with self._lock:
            self._upsert_node_locked(key, rec, cert_not_after)

    def _upsert_node_locked(
        self, key: str, rec: dict[str, Any], cert_not_after: float | None
    ) -> None:
        self.db.execute(
            "INSERT INTO central_nodes(key, payload, cert_not_after, updated_at) "
            "VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
            "payload=excluded.payload, cert_not_after=excluded.cert_not_after, "
            "updated_at=excluded.updated_at",
            (key, json.dumps(rec), cert_not_after, rec.get("timestamp")),
        )
        self.db.commit()

    def list_nodes(self) -> list[tuple[str, dict[str, Any], float | None]]:
        with self._lock:
            return self._list_nodes_locked()

    def _list_nodes_locked(self) -> list[tuple[str, dict[str, Any], float | None]]:
        rows = self.db.execute(
            "SELECT key, payload, cert_not_after FROM central_nodes ORDER BY key"
        ).fetchall()
        out: list[tuple[str, dict[str, Any], float | None]] = []
        for key, payload, cert in rows:
            rec = json.loads(payload)
            out.append((key, rec, None if cert is None else float(cert)))
        return out

    def node_count(self) -> int:
        with self._lock:
            return int(self.db.execute("SELECT COUNT(*) FROM central_nodes").fetchone()[0])

    def add_events(self, recs: list[dict[str, Any]]) -> None:
        if not recs:
            return
        with self._lock:
            self._add_events_locked(recs)

    def _add_events_locked(self, recs: list[dict[str, Any]]) -> None:
        self.db.executemany(
            "INSERT INTO central_events(node_id, node_uuid, payload, created_at) "
            "VALUES(?,?,?,?)",
            [
                (
                    e.get("node_id"),
                    e.get("node_uuid"),
                    json.dumps(e),
                    e.get("timestamp"),
                )
                for e in recs
            ],
        )
        extra = self._event_count_locked() - self.max_events
        if extra > 0:
            self.db.execute(
                "DELETE FROM central_events WHERE id IN ("
                "SELECT id FROM central_events ORDER BY id ASC LIMIT ?)",
                (extra,),
            )
        self.db.commit()

    def list_events(
        self, node_id: str | None = None, node_uuid: str | None = None
    ) -> list[dict[str, Any]]:
        with self._lock:
            return self._list_events_locked(node_id, node_uuid)

    def _list_events_locked(
        self, node_id: str | None = None, node_uuid: str | None = None
    ) -> list[dict[str, Any]]:
        q = "SELECT payload FROM central_events"
        args: list[Any] = []
        where: list[str] = []
        if node_id is not None:
            where.append("node_id = ?")
            args.append(node_id)
        if node_uuid is not None:
            where.append("node_uuid = ?")
            args.append(node_uuid)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY id ASC"
        return [json.loads(p) for (p,) in self.db.execute(q, args)]

    def event_count(self) -> int:
        with self._lock:
            return self._event_count_locked()

    def _event_count_locked(self) -> int:
        return int(self.db.execute("SELECT COUNT(*) FROM central_events").fetchone()[0])


def load_into(
    store: CentralStore,
    nodes: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
    cert_not_after: dict[str, float],
) -> None:
    """Replace in-memory state with what is on disk."""
    nodes.clear()
    events.clear()
    cert_not_after.clear()
    for key, rec, cert in store.list_nodes():
        nodes[key] = rec
        if cert is not None:
            cert_not_after[key] = cert
    events.extend(store.list_events())
