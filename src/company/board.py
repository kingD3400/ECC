"""Company task board, backed by the ECC state store's ``work_items`` table.

The company does not get its own board. It writes into the table the Node CLI
(``scripts/work-items.js``) and the control pane already read, so a plan created
here shows up on the existing kanban with no UI changes.

Two status vocabularies meet in this module:

* The **DB status** column, whose values must fall in the buckets that
  ``normalizeWorkItemStatus`` (``scripts/lib/control-pane/state.js``) understands
  — anything unrecognized silently becomes ``ready``, which would make an
  ungated proposal look startable.
* The **company status**, the richer lifecycle this runtime tracks, stored in
  ``metadata.company_status``.

``_DB_STATUS`` below is the mapping between them. A proposed item is genuinely
blocked — on the CEO's gate — so it stores ``blocked`` with a blocker reason,
and the existing board renders it correctly without knowing what a plan is.

Metadata keys are snake_case on purpose: the Node reader camelCases them
(``normalizeObjectKeys``), so ``assignee_kind`` arrives as ``assigneeKind``,
which is what ``classifyAssignee`` looks for.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from company.paths import state_db_path

#: DDL copied from migration 002 in ``scripts/lib/state-store/migrations.js``.
#: Identical shape so either side can create the table first.
WORK_ITEMS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS work_items (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  source_id TEXT,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  priority TEXT,
  url TEXT,
  owner TEXT,
  repo_root TEXT,
  session_id TEXT,
  metadata TEXT NOT NULL CHECK (json_valid(metadata)),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_work_items_status_updated_at
  ON work_items (status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_work_items_source_source_id
  ON work_items (source, source_id);
CREATE INDEX IF NOT EXISTS idx_work_items_session_id_updated_at
  ON work_items (session_id, updated_at DESC);
"""

#: ``source`` value marking a row as owned by the agent company.
COMPANY_SOURCE = "company"


class CompanyStatus(StrEnum):
    """Lifecycle of a company work item."""

    PROPOSED = "proposed"
    READY = "ready"
    RUNNING = "running"
    DONE = "done"
    RETURNED = "returned"
    REJECTED = "rejected"


#: company status -> (db status, blocker reason or None)
_DB_STATUS: dict[CompanyStatus, tuple[str, str | None]] = {
    CompanyStatus.PROPOSED: ("blocked", "awaiting-gate"),
    CompanyStatus.READY: ("ready", None),
    CompanyStatus.RUNNING: ("running", None),
    CompanyStatus.DONE: ("done", None),
    CompanyStatus.RETURNED: ("blocked", "qa-returned"),
    CompanyStatus.REJECTED: ("cancelled", None),
}

#: Company statuses that count against a role's ``max_concurrent``.
IN_FLIGHT_STATUSES = frozenset({CompanyStatus.READY, CompanyStatus.RUNNING, CompanyStatus.RETURNED})


def db_status_for(status: CompanyStatus) -> str:
    """The ``status`` column value for a company status."""
    return _DB_STATUS[status][0]


def blocker_for(status: CompanyStatus) -> str | None:
    """The blocker reason a company status implies, if any."""
    return _DB_STATUS[status][1]


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class WorkItem:
    """A company task as stored on the shared board."""

    id: str
    title: str
    role: str
    capability: str
    plan_id: str
    status: CompanyStatus = CompanyStatus.PROPOSED
    priority: str = "normal"
    deliverable: str = ""
    depends_on: tuple[str, ...] = ()
    repo_root: str | None = None
    session_id: str | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    extra: dict[str, Any] = field(default_factory=dict)

    def metadata(self) -> dict[str, Any]:
        """Metadata payload written to the ``metadata`` column."""
        payload: dict[str, Any] = {
            "assignee_kind": "agent",
            "company_status": self.status.value,
            "company_role": self.role,
            "plan_id": self.plan_id,
            "capability": self.capability,
            "deliverable": self.deliverable,
            "depends_on": list(self.depends_on),
        }
        blocker = blocker_for(self.status)
        if blocker is not None:
            payload["blocker"] = blocker
        payload.update(self.extra)
        return payload

    def to_row(self) -> tuple[Any, ...]:
        return (
            self.id,
            COMPANY_SOURCE,
            self.plan_id,
            self.title,
            db_status_for(self.status),
            self.priority,
            None,
            self.role,
            self.repo_root,
            self.session_id,
            json.dumps(self.metadata(), separators=(",", ":"), sort_keys=True),
            self.created_at,
            self.updated_at,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "role": self.role,
            "capability": self.capability,
            "planId": self.plan_id,
            "status": self.status.value,
            "dbStatus": db_status_for(self.status),
            "priority": self.priority,
            "deliverable": self.deliverable,
            "dependsOn": list(self.depends_on),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


def _row_to_item(row: sqlite3.Row) -> WorkItem:
    try:
        metadata = json.loads(row["metadata"]) or {}
    except (TypeError, ValueError):
        metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}

    raw_status = str(metadata.get("company_status", ""))
    try:
        status = CompanyStatus(raw_status)
    except ValueError:
        # A row edited by the Node CLI may have moved without updating our
        # metadata; fall back to the DB column rather than dropping the item.
        status = _company_status_from_db(str(row["status"]))

    known = {"assignee_kind", "company_status", "company_role", "plan_id", "capability", "deliverable", "depends_on", "blocker"}
    depends_on = metadata.get("depends_on")

    return WorkItem(
        id=str(row["id"]),
        title=str(row["title"]),
        role=str(metadata.get("company_role") or row["owner"] or ""),
        capability=str(metadata.get("capability", "")),
        plan_id=str(metadata.get("plan_id") or row["source_id"] or ""),
        status=status,
        priority=str(row["priority"] or "normal"),
        deliverable=str(metadata.get("deliverable", "")),
        depends_on=tuple(str(dep) for dep in depends_on) if isinstance(depends_on, list) else (),
        repo_root=str(row["repo_root"]) if row["repo_root"] else None,
        session_id=str(row["session_id"]) if row["session_id"] else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        extra={key: value for key, value in metadata.items() if key not in known},
    )


def _company_status_from_db(db_status: str) -> CompanyStatus:
    normalized = db_status.strip().lower()
    if normalized in {"done", "closed", "resolved", "merged"}:
        return CompanyStatus.DONE
    if normalized == "cancelled":
        return CompanyStatus.REJECTED
    if normalized in {"running", "in-progress", "active", "working"}:
        return CompanyStatus.RUNNING
    if normalized in {"blocked", "needs-review", "failed", "stalled"}:
        return CompanyStatus.RETURNED
    return CompanyStatus.READY


class Board:
    """Read/write access to company rows in the ``work_items`` table."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else state_db_path()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def ensure_schema(self) -> None:
        """Create ``work_items`` if the Node state store has not run yet."""
        with self._connect() as connection:
            connection.executescript(WORK_ITEMS_SCHEMA_SQL)

    def upsert(self, item: WorkItem) -> None:
        """Insert or replace a single work item."""
        self.upsert_many([item])

    def upsert_many(self, items: Iterable[WorkItem]) -> int:
        """Insert or replace several work items in one transaction."""
        rows = [item.to_row() for item in items]
        if not rows:
            return 0
        with self._connect() as connection:
            connection.executemany(
                "INSERT INTO work_items"
                " (id, source, source_id, title, status, priority, url, owner, repo_root, session_id, metadata, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET"
                "  source = excluded.source,"
                "  source_id = excluded.source_id,"
                "  title = excluded.title,"
                "  status = excluded.status,"
                "  priority = excluded.priority,"
                "  owner = excluded.owner,"
                "  repo_root = excluded.repo_root,"
                "  session_id = excluded.session_id,"
                "  metadata = excluded.metadata,"
                "  updated_at = excluded.updated_at",
                rows,
            )
        return len(rows)

    @staticmethod
    def _table_exists(connection: sqlite3.Connection) -> bool:
        """Whether ``work_items`` exists yet.

        Reads tolerate a missing table and return nothing, matching
        ``readWorkItems`` in ``scripts/lib/control-pane/state.js`` — querying the
        board before anything has written to it is normal, not an error.
        """
        row = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'work_items' LIMIT 1"
        ).fetchone()
        return row is not None

    def _select(self, where: str = "", params: Sequence[Any] = ()) -> list[WorkItem]:
        sql = f"SELECT * FROM work_items WHERE source = ?{where} ORDER BY created_at ASC, id ASC"
        with self._connect() as connection:
            if not self._table_exists(connection):
                return []
            rows = connection.execute(sql, (COMPANY_SOURCE, *params)).fetchall()
        return [_row_to_item(row) for row in rows]

    def list_items(
        self,
        *,
        plan_id: str | None = None,
        role: str | None = None,
        status: CompanyStatus | None = None,
    ) -> list[WorkItem]:
        """Company work items, optionally filtered."""
        where = ""
        params: list[Any] = []
        if plan_id is not None:
            where += " AND source_id = ?"
            params.append(plan_id)
        if role is not None:
            where += " AND owner = ?"
            params.append(role)

        items = self._select(where, params)
        if status is not None:
            items = [item for item in items if item.status is status]
        return items

    def get(self, item_id: str) -> WorkItem | None:
        """One work item by id, or ``None``."""
        items = self._select(" AND id = ?", (item_id,))
        return items[0] if items else None

    def set_status(self, item_id: str, status: CompanyStatus) -> WorkItem | None:
        """Move one item to a new company status."""
        item = self.get(item_id)
        if item is None:
            return None
        item.status = status
        item.updated_at = _now()
        self.upsert(item)
        return item

    def counts_by_role(self) -> dict[str, int]:
        """In-flight item count per role, for capacity checks."""
        counts: dict[str, int] = {}
        for item in self.list_items():
            if item.status in IN_FLIGHT_STATUSES:
                counts[item.role] = counts.get(item.role, 0) + 1
        return counts

    def plan_ids(self) -> list[str]:
        """Distinct plan ids on the board, newest first."""
        with self._connect() as connection:
            if not self._table_exists(connection):
                return []
            rows = connection.execute(
                "SELECT source_id, MAX(created_at) AS created FROM work_items"
                " WHERE source = ? AND source_id IS NOT NULL"
                " GROUP BY source_id ORDER BY created DESC",
                (COMPANY_SOURCE,),
            ).fetchall()
        return [str(row["source_id"]) for row in rows]

    def summarize(self, items: Sequence[WorkItem] | None = None) -> dict[str, Any]:
        """Counts by company status, for status output."""
        pool = list(items) if items is not None else self.list_items()
        by_status = {status.value: 0 for status in CompanyStatus}
        for item in pool:
            by_status[item.status.value] += 1
        return {"total": len(pool), "byStatus": by_status}
