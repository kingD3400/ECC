"""Append-only run log and per-role counters for the agent company.

Every state change worth auditing — a plan proposed, a task routed, a gate
decision, a routing failure — lands as one JSON object per line. JSONL because
it survives partial writes and concatenates across runs without a parser.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from company.paths import telemetry_dir

#: Event names emitted by this runtime.
EVENT_PLAN_PROPOSED = "plan_proposed"
EVENT_TASK_ROUTED = "task_routed"
EVENT_TASK_UNROUTABLE = "task_unroutable"
EVENT_PLAN_APPROVED = "plan_approved"
EVENT_PLAN_REJECTED = "plan_rejected"
EVENT_STATUS_CHANGED = "status_changed"
EVENT_MESSAGE_SENT = "message_sent"


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class Event:
    """One telemetry record."""

    event: str
    timestamp: str
    payload: dict[str, Any]

    def encode(self) -> str:
        return json.dumps({"event": self.event, "timestamp": self.timestamp, **self.payload}, separators=(",", ":"), sort_keys=True)


class Telemetry:
    """JSONL writer for company events.

    Set ``ECC_COMPANY_TELEMETRY=0`` to disable writes entirely; the recorder
    still returns the events so callers can surface them without persisting.
    """

    def __init__(self, log_path: str | Path | None = None, *, enabled: bool | None = None) -> None:
        if enabled is None:
            enabled = os.environ.get("ECC_COMPANY_TELEMETRY", "1").strip() not in {"0", "false", "no"}
        self.enabled = enabled
        if log_path is not None:
            self.log_path = Path(log_path)
        else:
            self.log_path = telemetry_dir() / f"{datetime.now(UTC):%Y-%m-%d}.jsonl"

    def record(self, event: str, **payload: Any) -> Event:
        """Append one event and return it."""
        record = Event(event=event, timestamp=_now(), payload=payload)
        if not self.enabled:
            return record
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(record.encode() + "\n")
        except OSError:
            # Telemetry must never take the company down.
            pass
        return record

    def read(self) -> Iterator[dict[str, Any]]:
        """Yield previously recorded events, skipping unparseable lines."""
        if not self.log_path.is_file():
            return
        with self.log_path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except ValueError:
                    continue
                if isinstance(parsed, dict):
                    yield parsed


def summarize(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate events into per-event and per-role counters."""
    by_event: dict[str, int] = {}
    by_role: dict[str, dict[str, int]] = {}

    for record in events:
        name = str(record.get("event", "unknown"))
        by_event[name] = by_event.get(name, 0) + 1

        role = record.get("role")
        if isinstance(role, str) and role:
            bucket = by_role.setdefault(role, {})
            bucket[name] = bucket.get(name, 0) + 1

    return {
        "totalEvents": sum(by_event.values()),
        "byEvent": dict(sorted(by_event.items())),
        "byRole": {role: dict(sorted(counts.items())) for role, counts in sorted(by_role.items())},
    }
