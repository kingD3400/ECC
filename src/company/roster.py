"""Company roster: roles, reporting lines, capabilities, and delegation.

Loads ``config/agent-company.yaml`` and validates it beyond what the JSON Schema
can express — reference integrity, a single root, and acyclic reporting lines.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from company.paths import agents_dir, roster_path


class RosterError(ValueError):
    """Raised when a roster file is structurally invalid."""


@dataclass(frozen=True)
class Role:
    """One seat in the company."""

    id: str
    title: str
    reports_to: str | None
    capabilities: tuple[str, ...]
    agent: str | None = None
    skills: tuple[str, ...] = ()
    may_delegate_to: tuple[str, ...] = ()
    max_concurrent: int = 1
    gate: bool = False
    integrations: tuple[str, ...] = ()

    @property
    def is_root(self) -> bool:
        return self.reports_to is None


@dataclass(frozen=True)
class Company:
    """Company-level settings."""

    name: str
    gate_owner: str
    orchestrator: str


@dataclass
class Roster:
    """The validated org chart."""

    version: int
    company: Company
    roles: dict[str, Role] = field(default_factory=dict)

    def __iter__(self) -> Iterator[Role]:
        return iter(self.roles.values())

    def __len__(self) -> int:
        return len(self.roles)

    def __contains__(self, role_id: object) -> bool:
        return role_id in self.roles

    def get(self, role_id: str) -> Role:
        """Return a role, raising ``KeyError`` with a useful message if absent."""
        try:
            return self.roles[role_id]
        except KeyError:
            raise KeyError(f"Unknown role: {role_id!r}") from None

    @property
    def root(self) -> Role:
        """The single role with no manager."""
        for role in self.roles.values():
            if role.is_root:
                return role
        raise RosterError("Roster has no root role")

    def reports_chain(self, role_id: str) -> list[str]:
        """Role ids from ``role_id`` up to the root, inclusive of both ends."""
        chain: list[str] = []
        seen: set[str] = set()
        current: str | None = role_id
        while current is not None:
            if current in seen:
                raise RosterError(f"Reporting cycle at {current!r}")
            seen.add(current)
            chain.append(current)
            current = self.get(current).reports_to
        return chain

    def direct_reports(self, role_id: str) -> list[str]:
        """Role ids that report directly to ``role_id``, in roster order."""
        return [rid for rid, role in self.roles.items() if role.reports_to == role_id]

    def can_delegate(self, from_role: str, to_role: str) -> bool:
        """Whether ``from_role`` is permitted to hand work to ``to_role``."""
        self.get(to_role)
        return to_role in self.get(from_role).may_delegate_to

    def delegation_closure(self, from_role: str) -> set[str]:
        """Every role reachable from ``from_role`` by repeated delegation.

        Excludes ``from_role`` itself unless it is genuinely reachable in a
        cycle. Used by the orchestrator to decide whether a task can legally
        reach a candidate role at all.
        """
        reachable: set[str] = set()
        queue = list(self.get(from_role).may_delegate_to)
        while queue:
            current = queue.pop()
            if current in reachable:
                continue
            reachable.add(current)
            queue.extend(self.get(current).may_delegate_to)
        return reachable

    def roles_with_capability(self, capability: str) -> list[Role]:
        """Roles advertising ``capability``, in roster order."""
        return [role for role in self.roles.values() if capability in role.capabilities]

    def capabilities(self) -> set[str]:
        """Every capability any role advertises."""
        return {cap for role in self.roles.values() for cap in role.capabilities}

    def gate_roles(self) -> list[Role]:
        """Roles that may send work backwards."""
        return [role for role in self.roles.values() if role.gate]

    def org_edges(self) -> list[tuple[str, str]]:
        """``(manager, report)`` pairs, for rendering the org chart."""
        return [(role.reports_to, role.id) for role in self.roles.values() if role.reports_to is not None]

    def to_dict(self) -> dict[str, Any]:
        """Plain-data view, for ``--json`` output and the control pane."""
        return {
            "version": self.version,
            "company": {
                "name": self.company.name,
                "gateOwner": self.company.gate_owner,
                "orchestrator": self.company.orchestrator,
            },
            "roles": [
                {
                    "id": role.id,
                    "title": role.title,
                    "reportsTo": role.reports_to,
                    "agent": role.agent,
                    "skills": list(role.skills),
                    "capabilities": list(role.capabilities),
                    "mayDelegateTo": list(role.may_delegate_to),
                    "maxConcurrent": role.max_concurrent,
                    "gate": role.gate,
                    "integrations": list(role.integrations),
                }
                for role in self.roles.values()
            ],
            "edges": [{"from": manager, "to": report} for manager, report in self.org_edges()],
        }


def _require_mapping(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RosterError(f"{what} must be a mapping, got {type(value).__name__}")
    return value


def _string_tuple(value: Any, what: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise RosterError(f"{what} must be a list of strings")
    return tuple(value)


def _parse_role(role_id: str, raw: Any) -> Role:
    data = _require_mapping(raw, f"Role {role_id!r}")

    for required in ("title", "capabilities"):
        if required not in data:
            raise RosterError(f"Role {role_id!r} is missing required field {required!r}")
    if "reports_to" not in data:
        raise RosterError(f"Role {role_id!r} is missing required field 'reports_to'")

    capabilities = _string_tuple(data.get("capabilities"), f"Role {role_id!r} capabilities")
    if not capabilities:
        raise RosterError(f"Role {role_id!r} must advertise at least one capability")

    reports_to = data.get("reports_to")
    if reports_to is not None and not isinstance(reports_to, str):
        raise RosterError(f"Role {role_id!r} reports_to must be a role id or null")

    agent = data.get("agent")
    if agent is not None and not isinstance(agent, str):
        raise RosterError(f"Role {role_id!r} agent must be a string")

    max_concurrent = data.get("max_concurrent", 1)
    if not isinstance(max_concurrent, int) or isinstance(max_concurrent, bool) or max_concurrent < 1:
        raise RosterError(f"Role {role_id!r} max_concurrent must be an integer >= 1")

    gate = data.get("gate", False)
    if not isinstance(gate, bool):
        raise RosterError(f"Role {role_id!r} gate must be a boolean")

    return Role(
        id=role_id,
        title=data["title"],
        reports_to=reports_to,
        capabilities=capabilities,
        agent=agent,
        skills=_string_tuple(data.get("skills"), f"Role {role_id!r} skills"),
        may_delegate_to=_string_tuple(data.get("may_delegate_to"), f"Role {role_id!r} may_delegate_to"),
        max_concurrent=max_concurrent,
        gate=gate,
        integrations=_string_tuple(data.get("integrations"), f"Role {role_id!r} integrations"),
    )


def _validate_references(roster: Roster, *, check_agent_files: bool) -> None:
    known = set(roster.roles)

    for role in roster.roles.values():
        if role.reports_to is not None and role.reports_to not in known:
            raise RosterError(f"Role {role.id!r} reports to unknown role {role.reports_to!r}")
        for target in role.may_delegate_to:
            if target not in known:
                raise RosterError(f"Role {role.id!r} may_delegate_to unknown role {target!r}")
            if target == role.id:
                raise RosterError(f"Role {role.id!r} may not delegate to itself")

    roots = [role.id for role in roster.roles.values() if role.is_root]
    if len(roots) != 1:
        raise RosterError(f"Roster must have exactly one root role, found {len(roots)}: {sorted(roots)}")

    for role_id in roster.roles:
        roster.reports_chain(role_id)

    for key, value in (("gate_owner", roster.company.gate_owner), ("orchestrator", roster.company.orchestrator)):
        if value not in known:
            raise RosterError(f"company.{key} references unknown role {value!r}")

    if check_agent_files:
        missing = [
            f"{role.id} -> agents/{role.agent}.md"
            for role in roster.roles.values()
            if role.agent and not (agents_dir() / f"{role.agent}.md").is_file()
        ]
        if missing:
            raise RosterError("Roster references missing agent files: " + ", ".join(missing))


def parse_roster(data: Any, *, check_agent_files: bool = True) -> Roster:
    """Build a validated :class:`Roster` from already-loaded YAML data."""
    document = _require_mapping(data, "Roster document")

    version = document.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise RosterError("Roster 'version' must be an integer")

    company_data = _require_mapping(document.get("company"), "Roster 'company'")
    for required in ("name", "gate_owner", "orchestrator"):
        if not isinstance(company_data.get(required), str):
            raise RosterError(f"company.{required} must be a string")

    roles_data = _require_mapping(document.get("roles"), "Roster 'roles'")
    if not roles_data:
        raise RosterError("Roster must define at least one role")

    roster = Roster(
        version=version,
        company=Company(
            name=company_data["name"],
            gate_owner=company_data["gate_owner"],
            orchestrator=company_data["orchestrator"],
        ),
        roles={role_id: _parse_role(role_id, raw) for role_id, raw in roles_data.items()},
    )
    _validate_references(roster, check_agent_files=check_agent_files)
    return roster


def load_roster(path: str | Path | None = None, *, check_agent_files: bool = True) -> Roster:
    """Load and validate the company roster from disk."""
    resolved = Path(path) if path is not None else roster_path()
    if not resolved.is_file():
        raise RosterError(f"Roster file not found: {resolved}")
    with resolved.open(encoding="utf-8") as handle:
        return parse_roster(yaml.safe_load(handle), check_agent_files=check_agent_files)


def format_org_chart(roster: Roster) -> str:
    """Render the roster as an indented tree, for terminal output."""
    lines: list[str] = []

    def walk(role_id: str, depth: int) -> None:
        role = roster.get(role_id)
        marker = " [gate]" if role.gate else ""
        lines.append(f"{'  ' * depth}{role.id} — {role.title}{marker}")
        for child in roster.direct_reports(role_id):
            walk(child, depth + 1)

    walk(roster.root.id, 0)
    return "\n".join(lines)


def role_load(roster: Roster, counts: dict[str, int]) -> list[dict[str, Any]]:
    """Join per-role in-flight counts onto the roster for capacity views."""
    return [
        {
            "id": role.id,
            "title": role.title,
            "inFlight": counts.get(role.id, 0),
            "maxConcurrent": role.max_concurrent,
            "saturated": counts.get(role.id, 0) >= role.max_concurrent,
        }
        for role in roster.roles.values()
    ]


def available_roles(roster: Roster, candidates: Iterable[Role], counts: dict[str, int]) -> list[Role]:
    """Filter ``candidates`` down to roles with spare capacity."""
    return [role for role in candidates if counts.get(role.id, 0) < role.max_concurrent]
