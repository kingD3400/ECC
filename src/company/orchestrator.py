"""The Chief: goal decomposition, routing, and dispatch.

Decomposition prefers an LLM when one is configured and falls back to a
deterministic rule-based pass otherwise, so the runtime — and the whole test
suite — works with no API keys.

Routing is a fixed sequence of constraints, applied in order, stopping at the
first that fails: capability match, delegation permission, capacity, priority.
A task that cannot be routed is reported as such rather than forced onto a
poorly-fitting role; that gap is exactly what the CEO needs to see.

Dispatch never starts work. It writes proposed work items and handoff messages,
and stops at the gate (see :mod:`company.gate`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from company.board import Board, CompanyStatus, WorkItem
from company.bus import Bus, TaskPriority, task_handoff
from company.roster import Roster, load_roster
from company.telemetry import (
    EVENT_MESSAGE_SENT,
    EVENT_PLAN_PROPOSED,
    EVENT_TASK_ROUTED,
    EVENT_TASK_UNROUTABLE,
    Telemetry,
)


def session_for(role_id: str) -> str:
    """Bus address for a role.

    Namespaced so company participants never collide with real ecc2 session ids
    in the shared ``messages`` table.
    """
    return f"company:{role_id}"


@dataclass(frozen=True)
class Task:
    """One unit of work: a single owner, a single deliverable, one capability."""

    id: str
    title: str
    capability: str
    deliverable: str
    depends_on: tuple[str, ...] = ()
    priority: TaskPriority = TaskPriority.NORMAL

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "capability": self.capability,
            "deliverable": self.deliverable,
            "dependsOn": list(self.depends_on),
            "priority": self.priority.value,
        }


@dataclass(frozen=True)
class Assignment:
    """A task plus the routing decision made for it."""

    task: Task
    role: str | None
    reason: str

    @property
    def routed(self) -> bool:
        return self.role is not None

    def to_dict(self) -> dict[str, Any]:
        return {**self.task.to_dict(), "role": self.role, "reason": self.reason}


@dataclass
class Plan:
    """A decomposed, routed goal — proposed, never started."""

    id: str
    goal: str
    assignments: list[Assignment] = field(default_factory=list)
    created_at: str = ""

    @property
    def routed(self) -> list[Assignment]:
        return [assignment for assignment in self.assignments if assignment.routed]

    @property
    def unroutable(self) -> list[Assignment]:
        return [assignment for assignment in self.assignments if not assignment.routed]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "goal": self.goal,
            "createdAt": self.created_at,
            "taskCount": len(self.assignments),
            "routedCount": len(self.routed),
            "unroutableCount": len(self.unroutable),
            "tasks": [assignment.to_dict() for assignment in self.assignments],
        }


# --------------------------------------------------------------------------
# Decomposition
# --------------------------------------------------------------------------

#: Capability -> keywords that imply it. Ordered so the emitted plan reads in a
#: sensible sequence: understand, then make, then check.
_KEYWORD_CAPABILITIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("research", ("research", "investigate", "analyze", "analyse", "compare", "landscape", "competitor", "market", "benchmark")),
    ("lead_gen", ("lead", "leads", "prospect", "prospects", "outreach", "pipeline", "icp", "customer")),
    ("script", ("video", "script", "short", "shorts", "reel", "tiktok", "youtube", "shortform", "short-form")),
    ("longform", ("article", "post", "essay", "blog", "longform", "long-form", "whitepaper", "guide", "writeup")),
    ("design", ("design", "asset", "assets", "visual", "thumbnail", "graphic", "brand", "mockup", "illustration")),
    ("workflow_automation", ("schedule", "launch", "campaign", "track", "rollout", "calendar")),
)

#: Capabilities that produce a draft needing QA review.
_CONTENT_CAPABILITIES = frozenset({"script", "longform"})

_HIGH_PRIORITY_WORDS = ("urgent", "asap", "immediately", "critical", "today", "blocker")


def _tokens(goal: str) -> set[str]:
    return set(re.findall(r"[a-z0-9-]+", goal.lower()))


def _detect_capabilities(goal: str) -> list[str]:
    """Capabilities implied by the goal text, in canonical order."""
    words = _tokens(goal)
    return [capability for capability, keywords in _KEYWORD_CAPABILITIES if words.intersection(keywords)]


def _detect_priority(goal: str) -> TaskPriority:
    words = _tokens(goal)
    return TaskPriority.HIGH if words.intersection(_HIGH_PRIORITY_WORDS) else TaskPriority.NORMAL


def decompose_rule_based(goal: str) -> list[Task]:
    """Deterministic decomposition. No LLM, no network, stable output.

    Produces a vertical slice: understand the material, make the thing, check
    the thing. Content tasks always depend on research, and every draft always
    gets a QA task — the quality gate is not optional.
    """
    goal = goal.strip()
    priority = _detect_priority(goal)
    detected = _detect_capabilities(goal)
    tasks: list[Task] = []
    counter = 0

    def next_id() -> str:
        nonlocal counter
        counter += 1
        return f"t{counter}"

    content_capabilities = [capability for capability in detected if capability in _CONTENT_CAPABILITIES]
    needs_research = "research" in detected or bool(content_capabilities)

    research_id: str | None = None
    if needs_research:
        research_id = next_id()
        tasks.append(
            Task(
                id=research_id,
                title=f"Gather source material and evidence for: {goal}",
                capability="research",
                deliverable="Research brief with cited sources",
                priority=priority,
            )
        )

    if "lead_gen" in detected:
        tasks.append(
            Task(
                id=next_id(),
                title=f"Identify and qualify leads for: {goal}",
                capability="lead_gen",
                deliverable="Scored lead list with warm paths",
                depends_on=(research_id,) if research_id else (),
                priority=priority,
            )
        )

    content_ids: list[str] = []
    for capability in content_capabilities:
        content_id = next_id()
        content_ids.append(content_id)
        label = "short-form script" if capability == "script" else "longform piece"
        tasks.append(
            Task(
                id=content_id,
                title=f"Draft the {label} for: {goal}",
                capability=capability,
                deliverable=f"Reviewed {label} draft",
                depends_on=(research_id,) if research_id else (),
                priority=priority,
            )
        )
        tasks.append(
            Task(
                id=next_id(),
                title=f"Quality review of the {label}",
                capability="quality_gate",
                deliverable="Pass, or findings the author can act on",
                depends_on=(content_id,),
                priority=priority,
            )
        )

    if "design" in detected:
        tasks.append(
            Task(
                id=next_id(),
                title=f"Produce visual assets for: {goal}",
                capability="design",
                deliverable="Assets plus the design-system tokens they use",
                depends_on=(research_id,) if research_id else (),
                priority=priority,
            )
        )

    if "workflow_automation" in detected:
        tasks.append(
            Task(
                id=next_id(),
                title=f"Schedule and track delivery for: {goal}",
                capability="workflow_automation",
                deliverable="Tracked schedule with owners and dates",
                depends_on=tuple(content_ids),
                priority=priority,
            )
        )

    if not tasks:
        # Nothing matched. Understanding the goal is always a defensible first
        # move, and it surfaces the ambiguity rather than guessing at output.
        tasks.append(
            Task(
                id=next_id(),
                title=f"Clarify scope and gather context for: {goal}",
                capability="research",
                deliverable="Scoped brief with a recommended next step",
                priority=priority,
            )
        )

    return tasks


def _llm_configured() -> bool:
    """Whether an LLM provider looks configured for this environment."""
    if os.environ.get("ECC_COMPANY_LLM", "").strip() in {"0", "false", "no"}:
        return False
    return bool(os.environ.get("LLM_PROVIDER", "").strip())


_DECOMPOSE_PROMPT = """You decompose a company goal into tasks.

Goal: {goal}

Return ONLY a JSON array. Each element must be an object with:
  "title": one sentence, imperative
  "capability": exactly one of {capabilities}
  "deliverable": the artifact produced, not the activity
  "depends_on": array of zero or more earlier task indices (0-based integers)

Rules: one owner per task, one deliverable per task, slice vertically so one
end-to-end path completes before adding breadth. Every drafting task must be
followed by a task with capability "quality_gate".
"""


def decompose_with_llm(goal: str, capabilities: set[str]) -> list[Task] | None:
    """Ask a configured LLM to decompose the goal. ``None`` on any failure."""
    try:
        from llm import (  # noqa: PLC0415 - optional dependency path
            LLMInput,
            Message,
            get_provider,
        )

        provider = get_provider()
        prompt = _DECOMPOSE_PROMPT.format(goal=goal, capabilities=sorted(capabilities))
        output = provider.generate(LLMInput(messages=[Message(role="user", content=prompt)]))
        parsed = json.loads(_extract_json_array(str(getattr(output, "content", "") or "")))
    except Exception:
        # Any failure — missing package, missing key, bad JSON, network — falls
        # back to the deterministic path. Decomposition must never hard-fail.
        return None

    if not isinstance(parsed, list) or not parsed:
        return None

    tasks: list[Task] = []
    for index, raw in enumerate(parsed):
        if not isinstance(raw, dict):
            return None
        capability = str(raw.get("capability", "")).strip()
        title = str(raw.get("title", "")).strip()
        if capability not in capabilities or not title:
            return None
        depends_raw = raw.get("depends_on") or []
        depends_on = tuple(
            f"t{int(dep) + 1}" for dep in depends_raw if isinstance(dep, int) and 0 <= int(dep) < index
        )
        tasks.append(
            Task(
                id=f"t{index + 1}",
                title=title,
                capability=capability,
                deliverable=str(raw.get("deliverable", "")).strip(),
                depends_on=depends_on,
                priority=_detect_priority(goal),
            )
        )
    return tasks


def _extract_json_array(text: str) -> str:
    """Pull the first JSON array out of a model response."""
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return "[]"
    return text[start : end + 1]


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------


def _plan_id(goal: str, *, now: datetime | None = None) -> str:
    moment = now or datetime.now(UTC)
    digest = hashlib.sha256(goal.encode("utf-8")).hexdigest()[:4]
    return f"plan-{moment:%Y%m%d-%H%M%S}-{digest}"


class Orchestrator:
    """The Chief. Decomposes, routes, and proposes — never starts work."""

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
    def role_id(self) -> str:
        """The role the orchestrator acts as."""
        return self.roster.company.orchestrator

    def reachable_roles(self) -> set[str]:
        """Roles the orchestrator may route to, directly or transitively."""
        return self.roster.delegation_closure(self.role_id) | {self.role_id}

    def decompose(self, goal: str, *, use_llm: bool | None = None) -> list[Task]:
        """Break a goal into tasks, preferring an LLM when one is configured."""
        if use_llm is None:
            use_llm = _llm_configured()
        if use_llm:
            tasks = decompose_with_llm(goal, self.roster.capabilities())
            if tasks:
                return tasks
        return decompose_rule_based(goal)

    def route(self, task: Task, counts: dict[str, int] | None = None) -> Assignment:
        """Pick a role for one task, or explain why none fits."""
        load = dict(counts) if counts is not None else self.board.counts_by_role()

        candidates = self.roster.roles_with_capability(task.capability)
        if not candidates:
            return Assignment(task, None, f"no role advertises capability {task.capability!r}")

        allowed = self.reachable_roles()
        reachable = [role for role in candidates if role.id in allowed]
        if not reachable:
            names = ", ".join(sorted(role.id for role in candidates))
            return Assignment(task, None, f"capability {task.capability!r} only held by unreachable roles: {names}")

        with_capacity = [role for role in reachable if load.get(role.id, 0) < role.max_concurrent]
        if not with_capacity:
            detail = ", ".join(f"{role.id} {load.get(role.id, 0)}/{role.max_concurrent}" for role in reachable)
            return Assignment(task, None, f"all candidate roles saturated: {detail}")

        # Least-loaded wins; ties break on roster order, which is stable.
        chosen = min(with_capacity, key=lambda role: (load.get(role.id, 0), list(self.roster.roles).index(role.id)))
        return Assignment(task, chosen.id, f"capability {task.capability!r}, load {load.get(chosen.id, 0)}/{chosen.max_concurrent}")

    def plan(self, goal: str, *, use_llm: bool | None = None) -> Plan:
        """Decompose and route a goal into a proposed plan.

        Routing accounts for the load this plan itself creates, so a plan cannot
        over-assign a role beyond its ``max_concurrent`` in a single pass.
        """
        goal = goal.strip()
        if not goal:
            raise ValueError("Goal must not be empty")

        tasks = self.decompose(goal, use_llm=use_llm)
        load = self.board.counts_by_role()
        assignments: list[Assignment] = []

        for task in tasks:
            assignment = self.route(task, load)
            if assignment.role is not None:
                load[assignment.role] = load.get(assignment.role, 0) + 1
                self.telemetry.record(
                    EVENT_TASK_ROUTED, role=assignment.role, task=task.id, capability=task.capability
                )
            else:
                self.telemetry.record(
                    EVENT_TASK_UNROUTABLE, task=task.id, capability=task.capability, reason=assignment.reason
                )
            assignments.append(assignment)

        created_at = datetime.now(UTC).isoformat()
        return Plan(id=_plan_id(goal), goal=goal, assignments=assignments, created_at=created_at)

    def dispatch(self, plan: Plan, *, repo_root: str | None = None) -> list[WorkItem]:
        """Write the plan to the board as proposed work, and notify the roles.

        This does **not** start anything. Items land as
        :attr:`CompanyStatus.PROPOSED`, which stores a ``blocked`` DB status with
        an ``awaiting-gate`` blocker. Approval is a separate, human step.
        """
        self.board.ensure_schema()
        self.bus.ensure_schema()

        items = [
            WorkItem(
                id=f"{plan.id}-{assignment.task.id}",
                title=assignment.task.title,
                role=assignment.role or "",
                capability=assignment.task.capability,
                plan_id=plan.id,
                status=CompanyStatus.PROPOSED,
                priority=assignment.task.priority.value,
                deliverable=assignment.task.deliverable,
                depends_on=tuple(f"{plan.id}-{dep}" for dep in assignment.task.depends_on),
                repo_root=repo_root,
                extra={"goal": plan.goal, "routing_reason": assignment.reason},
            )
            for assignment in plan.assignments
            if assignment.role is not None
        ]
        self.board.upsert_many(items)

        messages = [
            (
                session_for(self.role_id),
                session_for(assignment.role or ""),
                task_handoff(
                    task=assignment.task.title,
                    context=f"plan={plan.id} item={plan.id}-{assignment.task.id} deliverable={assignment.task.deliverable}",
                    priority=assignment.task.priority,
                ),
            )
            for assignment in plan.assignments
            if assignment.role is not None
        ]
        if messages:
            self.bus.send_many(messages)
            self.telemetry.record(EVENT_MESSAGE_SENT, plan=plan.id, count=len(messages))

        self.telemetry.record(
            EVENT_PLAN_PROPOSED,
            plan=plan.id,
            goal=plan.goal,
            tasks=len(plan.assignments),
            routed=len(plan.routed),
            unroutable=len(plan.unroutable),
        )
        return items
