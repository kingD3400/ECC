"""The human approval gate.

A plan lands as ``proposed`` and stays there. Nothing in this runtime promotes
it automatically — approval is a deliberate human act, performed by the role
named ``company.gate_owner`` in the roster.

This module is the only place company work items move from ``proposed`` to
``ready``, which is what makes the gate auditable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from company.board import Board, CompanyStatus, WorkItem
from company.bus import Bus, task_handoff
from company.orchestrator import session_for
from company.roster import Roster, load_roster
from company.telemetry import EVENT_PLAN_APPROVED, EVENT_PLAN_REJECTED, Telemetry


class GateError(RuntimeError):
    """Raised when a gate decision cannot be applied."""


@dataclass(frozen=True)
class GateDecision:
    """The outcome of an approve or reject call."""

    plan_id: str
    decision: str
    items: tuple[WorkItem, ...]
    actor: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "planId": self.plan_id,
            "decision": self.decision,
            "actor": self.actor,
            "itemCount": len(self.items),
            "items": [item.to_dict() for item in self.items],
        }


class Gate:
    """Approve or reject proposed plans."""

    def __init__(
        self,
        roster: Roster | None = None,
        board: Board | None = None,
        bus: Bus | None = None,
        telemetry: Telemetry | None = None,
    ) -> None:
        self.roster = roster if roster is not None else load_roster()
        self.board = board if board is not None else Board()
        self.bus = bus if bus is not None else Bus()
        self.telemetry = telemetry if telemetry is not None else Telemetry()

    @property
    def owner(self) -> str:
        """The role permitted to make gate decisions."""
        return self.roster.company.gate_owner

    def pending(self, plan_id: str | None = None) -> list[WorkItem]:
        """Proposed items awaiting a decision."""
        return self.board.list_items(plan_id=plan_id, status=CompanyStatus.PROPOSED)

    def _decide(self, plan_id: str, status: CompanyStatus, actor: str | None) -> list[WorkItem]:
        actor = actor or self.owner
        if actor != self.owner:
            raise GateError(f"Only {self.owner!r} may make gate decisions, got {actor!r}")

        pending = self.pending(plan_id)
        if not pending:
            raise GateError(f"No proposed work items found for plan {plan_id!r}")

        moved_at = datetime.now(UTC).isoformat()
        for item in pending:
            item.status = status
            item.updated_at = moved_at
        self.board.upsert_many(pending)
        return pending

    def approve(self, plan_id: str, *, actor: str | None = None) -> GateDecision:
        """Release a proposed plan for work.

        Every proposed item in the plan becomes ``ready``, and each assigned role
        receives a handoff saying so.
        """
        items = self._decide(plan_id, CompanyStatus.READY, actor)

        self.bus.ensure_schema()
        messages = [
            (
                session_for(self.owner),
                session_for(item.role),
                task_handoff(
                    task=item.title,
                    context=f"approved plan={plan_id} item={item.id} deliverable={item.deliverable}",
                    priority=item.priority,
                ),
            )
            for item in items
            if item.role
        ]
        if messages:
            self.bus.send_many(messages)

        self.telemetry.record(EVENT_PLAN_APPROVED, plan=plan_id, actor=actor or self.owner, items=len(items))
        return GateDecision(plan_id=plan_id, decision="approved", items=tuple(items), actor=actor or self.owner)

    def reject(self, plan_id: str, *, reason: str = "", actor: str | None = None) -> GateDecision:
        """Close a proposed plan without starting it."""
        items = self._decide(plan_id, CompanyStatus.REJECTED, actor)
        for item in items:
            item.extra["gate_reason"] = reason
        self.board.upsert_many(items)

        self.telemetry.record(
            EVENT_PLAN_REJECTED, plan=plan_id, actor=actor or self.owner, items=len(items), reason=reason
        )
        return GateDecision(plan_id=plan_id, decision="rejected", items=tuple(items), actor=actor or self.owner)
