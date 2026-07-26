"""Inter-agent comms over the ecc2 ``messages`` table.

This module does **not** define a new protocol. It is a Python encoder/decoder
for the envelope already defined in ``ecc2/src/comms/mod.rs``, so the Rust TUI,
the Node control pane, and this runtime all read and write the same rows.

The Rust ``MessageType`` enum is externally tagged (serde's default), so a task
handoff serializes as::

    {"TaskHandoff":{"task":"...","context":"...","priority":"normal"}}

Variant names stay PascalCase because the enum carries no ``rename_all``;
``TaskPriority`` *does* carry ``rename_all = "snake_case"``, so its values are
lowercase. The ``msg_type`` column stores the snake_case discriminator produced
by ``message_type_name`` in the same Rust file.

Field order matters: serde emits fields in declaration order, and the tests
assert byte equality against that, so the dicts below are built in the same
order as the Rust struct variants.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from company.paths import messages_db_path

#: DDL copied from ``ecc2/src/session/store.rs`` so the Python side can bootstrap
#: a database the Rust binary has not created yet. Identical column order and
#: types; ``CREATE TABLE IF NOT EXISTS`` keeps it a no-op against a live DB.
MESSAGES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_session TEXT NOT NULL,
    to_session TEXT NOT NULL,
    content TEXT NOT NULL,
    msg_type TEXT NOT NULL DEFAULT 'info',
    read INTEGER DEFAULT 0,
    timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_to ON messages(to_session, read);
"""


class TaskPriority(StrEnum):
    """Mirror of the Rust ``TaskPriority`` enum (snake_case values)."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"

    @classmethod
    def coerce(cls, value: TaskPriority | str | None) -> TaskPriority:
        if value is None:
            return cls.NORMAL
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).strip().lower())
        except ValueError:
            return cls.NORMAL

    @property
    def rank(self) -> int:
        """Ordering used for queue contention; higher wins."""
        return {"low": 0, "normal": 1, "high": 2, "critical": 3}[self.value]


#: Rust variant name -> ``msg_type`` discriminator, matching ``message_type_name``.
_VARIANT_TO_MSG_TYPE = {
    "TaskHandoff": "task_handoff",
    "Query": "query",
    "Response": "response",
    "Completed": "completed",
    "Conflict": "conflict",
}

MSG_TYPES = frozenset(_VARIANT_TO_MSG_TYPE.values())


@dataclass(frozen=True)
class Envelope:
    """A message body plus its ``msg_type`` discriminator."""

    variant: str
    payload: dict[str, Any]

    @property
    def msg_type(self) -> str:
        return _VARIANT_TO_MSG_TYPE[self.variant]

    def encode(self) -> str:
        """Serialize exactly as ``serde_json::to_string`` would (compact)."""
        return json.dumps({self.variant: self.payload}, separators=(",", ":"))


def task_handoff(task: str, context: str = "", priority: TaskPriority | str | None = None) -> Envelope:
    """A task assignment from one agent to another."""
    return Envelope(
        "TaskHandoff",
        {"task": task, "context": context, "priority": TaskPriority.coerce(priority).value},
    )


def query(question: str) -> Envelope:
    """One agent asking another for information."""
    return Envelope("Query", {"question": question})


def response(answer: str) -> Envelope:
    """A reply to a query."""
    return Envelope("Response", {"answer": answer})


def completed(summary: str, files_changed: Sequence[str] = ()) -> Envelope:
    """Notification that assigned work finished."""
    return Envelope("Completed", {"summary": summary, "files_changed": list(files_changed)})


def conflict(file: str, description: str) -> Envelope:
    """A collision between two agents on the same artifact."""
    return Envelope("Conflict", {"file": file, "description": description})


def decode(content: str) -> Envelope | None:
    """Parse a stored message body, or ``None`` if it is not a known envelope.

    Mirrors ``comms::parse`` in Rust: unknown shapes decode to ``None`` rather
    than raising, because the table also carries plain-text messages written by
    other tools.
    """
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or len(data) != 1:
        return None
    variant, payload = next(iter(data.items()))
    if variant not in _VARIANT_TO_MSG_TYPE or not isinstance(payload, dict):
        return None
    return Envelope(variant, payload)


def preview(msg_type: str, content: str) -> str:
    """One-line summary of a message, matching the Rust ``preview`` shape."""
    envelope = decode(content)
    if envelope is None:
        return f"{msg_type.replace('_', ' ')} {_truncate(content, 56)}"

    payload = envelope.payload
    if envelope.variant == "TaskHandoff":
        priority = TaskPriority.coerce(payload.get("priority"))
        task = _truncate(str(payload.get("task", "")), 48 if priority is not TaskPriority.NORMAL else 56)
        if priority is TaskPriority.NORMAL:
            return f"handoff {task}"
        return f"handoff [{priority.value}] {task}"
    if envelope.variant == "Query":
        return f"query {_truncate(str(payload.get('question', '')), 56)}"
    if envelope.variant == "Response":
        return f"response {_truncate(str(payload.get('answer', '')), 56)}"
    if envelope.variant == "Completed":
        files = payload.get("files_changed") or []
        summary = str(payload.get("summary", ""))
        if not files:
            return f"completed {_truncate(summary, 48)}"
        return f"completed {_truncate(summary, 40)} | {len(files)} files"
    return f"conflict {payload.get('file', '')} | {_truncate(str(payload.get('description', '')), 40)}"


def _truncate(value: str, max_chars: int) -> str:
    trimmed = value.strip()
    if len(trimmed) <= max_chars:
        return trimmed
    return trimmed[: max_chars - 1] + "…"


@dataclass(frozen=True)
class Message:
    """A row from the ``messages`` table."""

    id: int
    from_session: str
    to_session: str
    content: str
    msg_type: str
    read: bool
    timestamp: str

    @property
    def envelope(self) -> Envelope | None:
        return decode(self.content)

    @property
    def summary(self) -> str:
        return preview(self.msg_type, self.content)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "from": self.from_session,
            "to": self.to_session,
            "msgType": self.msg_type,
            "read": self.read,
            "timestamp": self.timestamp,
            "summary": self.summary,
        }


def _now() -> str:
    """RFC3339 UTC timestamp, matching ``chrono::Utc::now().to_rfc3339()``."""
    return datetime.now(UTC).isoformat()


class Bus:
    """Read/write access to the ``messages`` table."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else messages_db_path()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def ensure_schema(self) -> None:
        """Create the ``messages`` table if the ecc2 binary has not yet run."""
        with self._connect() as connection:
            connection.executescript(MESSAGES_SCHEMA_SQL)

    def send(self, from_session: str, to_session: str, envelope: Envelope, *, timestamp: str | None = None) -> int:
        """Insert one message and return its row id."""
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO messages (from_session, to_session, content, msg_type, timestamp)"
                " VALUES (?, ?, ?, ?, ?)",
                (from_session, to_session, envelope.encode(), envelope.msg_type, timestamp or _now()),
            )
            return int(cursor.lastrowid or 0)

    def send_many(self, messages: Iterable[tuple[str, str, Envelope]]) -> list[int]:
        """Insert several messages in one transaction."""
        ids: list[int] = []
        with self._connect() as connection:
            for from_session, to_session, envelope in messages:
                cursor = connection.execute(
                    "INSERT INTO messages (from_session, to_session, content, msg_type, timestamp)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (from_session, to_session, envelope.encode(), envelope.msg_type, _now()),
                )
                ids.append(int(cursor.lastrowid or 0))
        return ids

    def _query(self, sql: str, params: Sequence[Any] = ()) -> list[Message]:
        with self._connect() as connection:
            rows = connection.execute(sql, tuple(params)).fetchall()
        return [
            Message(
                id=int(row["id"]),
                from_session=str(row["from_session"]),
                to_session=str(row["to_session"]),
                content=str(row["content"]),
                msg_type=str(row["msg_type"]),
                read=bool(row["read"]),
                timestamp=str(row["timestamp"]),
            )
            for row in rows
        ]

    def inbox(self, session: str, *, unread_only: bool = False, limit: int = 50) -> list[Message]:
        """Messages addressed to ``session``, newest first."""
        sql = "SELECT * FROM messages WHERE to_session = ?"
        params: list[Any] = [session]
        if unread_only:
            sql += " AND read = 0"
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        return self._query(sql, params)

    def outbox(self, session: str, *, limit: int = 50) -> list[Message]:
        """Messages sent by ``session``, newest first."""
        return self._query(
            "SELECT * FROM messages WHERE from_session = ? ORDER BY id DESC LIMIT ?",
            (session, int(limit)),
        )

    def feed(self, *, limit: int = 50, msg_type: str | None = None) -> list[Message]:
        """The company-wide comms feed, newest first."""
        if msg_type is not None:
            return self._query(
                "SELECT * FROM messages WHERE msg_type = ? ORDER BY id DESC LIMIT ?",
                (msg_type, int(limit)),
            )
        return self._query("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (int(limit),))

    def mark_read(self, message_ids: Iterable[int]) -> int:
        """Mark messages read; returns the number of rows updated."""
        ids = [int(value) for value in message_ids]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as connection:
            cursor = connection.execute(f"UPDATE messages SET read = 1 WHERE id IN ({placeholders})", ids)
            return int(cursor.rowcount or 0)

    def unread_counts(self) -> dict[str, int]:
        """Unread message count per recipient session."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT to_session, COUNT(*) AS unread FROM messages WHERE read = 0 GROUP BY to_session"
            ).fetchall()
        return {str(row["to_session"]): int(row["unread"]) for row in rows}
