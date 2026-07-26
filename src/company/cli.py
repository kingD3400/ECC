"""Command-line entry point for the agent company.

    python -m company roster
    python -m company plan "Ship a launch video and a longform post"
    python -m company board --status proposed
    python -m company approve <plan-id>
    python -m company comms --limit 20

Every subcommand takes ``--json`` for machine-readable output, matching the
convention in ``scripts/work-items.js``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from company.board import Board, CompanyStatus
from company.bus import Bus
from company.gate import Gate, GateError
from company.integrations.registry import Registry
from company.orchestrator import Orchestrator
from company.roster import RosterError, format_org_chart, load_roster, role_load
from company.telemetry import Telemetry, summarize


def _emit(payload: Any, *, as_json: bool, text: str) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(text)


def _build_parser() -> argparse.ArgumentParser:
    # Common flags live on a parent parser rather than the top-level one so they
    # are accepted *after* the subcommand (`company board --json`), matching how
    # scripts/work-items.js is invoked. Declaring them in both places would let
    # the subparser's default clobber a value given before the subcommand.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Emit JSON")
    common.add_argument("--db", dest="state_db", default=None, help="State store path (work_items)")
    common.add_argument("--messages-db", dest="messages_db", default=None, help="ecc2 database path (messages)")
    common.add_argument("--roster", dest="roster_path", default=None, help="Roster YAML path")

    parser = argparse.ArgumentParser(prog="company", description="Run the ECC agent company.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("roster", parents=[common], help="Show the org chart and per-role load")

    plan_parser = sub.add_parser("plan", parents=[common], help="Decompose and route a goal into a proposed plan")
    plan_parser.add_argument("goal", nargs="+", help="The goal to plan")
    plan_parser.add_argument("--no-dispatch", action="store_true", help="Plan only; do not write to the board")
    plan_parser.add_argument("--no-llm", action="store_true", help="Force deterministic decomposition")

    board_parser = sub.add_parser("board", parents=[common], help="Show company work items")
    board_parser.add_argument("--status", choices=[status.value for status in CompanyStatus], default=None)
    board_parser.add_argument("--role", default=None, help="Filter by owning role")
    board_parser.add_argument("--plan", dest="plan_id", default=None, help="Filter by plan id")

    comms_parser = sub.add_parser("comms", parents=[common], help="Show the inter-agent comms feed")
    comms_parser.add_argument("--limit", type=int, default=25)
    comms_parser.add_argument("--role", default=None, help="Show one role's inbox instead of the feed")
    comms_parser.add_argument("--unread", action="store_true", help="With --role, show unread only")

    approve_parser = sub.add_parser("approve", parents=[common], help="Approve a proposed plan (the human gate)")
    approve_parser.add_argument("plan_id")
    approve_parser.add_argument("--actor", default=None, help="Role making the decision")

    reject_parser = sub.add_parser("reject", parents=[common], help="Reject a proposed plan")
    reject_parser.add_argument("plan_id")
    reject_parser.add_argument("--reason", default="")
    reject_parser.add_argument("--actor", default=None)

    sub.add_parser("integrations", parents=[common], help="Show integration adapters and MCP candidates")
    sub.add_parser("telemetry", parents=[common], help="Summarize recorded company events")

    return parser


def _cmd_roster(args: argparse.Namespace) -> int:
    roster = load_roster(args.roster_path)
    board = Board(args.state_db)
    counts = board.counts_by_role() if board.db_path.is_file() else {}
    load = role_load(roster, counts)

    payload = {**roster.to_dict(), "load": load}
    lines = [f"{roster.company.name} (gate: {roster.company.gate_owner}, orchestrator: {roster.company.orchestrator})", ""]
    lines.append(format_org_chart(roster))
    lines.append("")
    lines.append("Load:")
    for entry in load:
        flag = " SATURATED" if entry["saturated"] else ""
        lines.append(f"  {entry['id']:<16} {entry['inFlight']}/{entry['maxConcurrent']}{flag}")
    _emit(payload, as_json=args.json, text="\n".join(lines))
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    orchestrator = Orchestrator(
        roster=load_roster(args.roster_path),
        board=Board(args.state_db),
        bus=Bus(args.messages_db),
    )
    plan = orchestrator.plan(" ".join(args.goal), use_llm=False if args.no_llm else None)

    items = [] if args.no_dispatch else orchestrator.dispatch(plan)

    payload = {**plan.to_dict(), "dispatched": len(items)}
    lines = [f"{plan.id}  {plan.goal}", ""]
    for assignment in plan.assignments:
        target = assignment.role or "UNROUTABLE"
        lines.append(f"  {assignment.task.id:<4} {target:<16} {assignment.task.capability:<20} {assignment.task.title}")
        if not assignment.routed:
            lines.append(f"       -> {assignment.reason}")
    lines.append("")
    if args.no_dispatch:
        lines.append("Not dispatched (--no-dispatch).")
    else:
        lines.append(f"Wrote {len(items)} proposed work item(s). Approve with:")
        lines.append(f"  python -m company approve {plan.id}")
    if plan.unroutable:
        lines.append(f"{len(plan.unroutable)} task(s) could not be routed — escalate to the CEO.")
    _emit(payload, as_json=args.json, text="\n".join(lines))
    return 0


def _cmd_board(args: argparse.Namespace) -> int:
    board = Board(args.state_db)
    board.ensure_schema()
    status = CompanyStatus(args.status) if args.status else None
    items = board.list_items(plan_id=args.plan_id, role=args.role, status=status)

    payload = {"summary": board.summarize(items), "items": [item.to_dict() for item in items]}
    if not items:
        text = "No matching work items."
    else:
        lines = [f"{'ID':<34} {'ROLE':<16} {'STATUS':<10} TITLE"]
        lines += [f"{item.id:<34} {item.role:<16} {item.status.value:<10} {item.title}" for item in items]
        text = "\n".join(lines)
    _emit(payload, as_json=args.json, text=text)
    return 0


def _cmd_comms(args: argparse.Namespace) -> int:
    bus = Bus(args.messages_db)
    bus.ensure_schema()
    if args.role:
        from company.orchestrator import (
            session_for,  # noqa: PLC0415 - avoids a cycle at import time
        )

        messages = bus.inbox(session_for(args.role), unread_only=args.unread, limit=args.limit)
    else:
        messages = bus.feed(limit=args.limit)

    payload = {"count": len(messages), "messages": [message.to_dict() for message in messages]}
    if not messages:
        text = "No messages."
    else:
        text = "\n".join(
            f"{message.timestamp[:19]}  {message.from_session} -> {message.to_session}  {message.summary}"
            for message in messages
        )
    _emit(payload, as_json=args.json, text=text)
    return 0


def _cmd_gate(args: argparse.Namespace, *, approve: bool) -> int:
    gate = Gate(roster=load_roster(args.roster_path), board=Board(args.state_db), bus=Bus(args.messages_db))
    try:
        decision = (
            gate.approve(args.plan_id, actor=args.actor)
            if approve
            else gate.reject(args.plan_id, reason=args.reason, actor=args.actor)
        )
    except GateError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    text = f"{decision.decision} {decision.plan_id} ({len(decision.items)} item(s)) by {decision.actor}"
    _emit(decision.to_dict(), as_json=args.json, text=text)
    return 0


def _cmd_integrations(args: argparse.Namespace) -> int:
    described = Registry().describe()
    lines = []
    for entry in described:
        candidates = ", ".join(candidate["server"] for candidate in entry["mcpCandidates"]) or "none"
        lines.append(f"{entry['contract']:<8} {entry['adapter']:<12} mcp: {candidates}")
    _emit({"integrations": described}, as_json=args.json, text="\n".join(lines))
    return 0


def _cmd_telemetry(args: argparse.Namespace) -> int:
    stats = summarize(Telemetry().read())
    lines = [f"Total events: {stats['totalEvents']}", ""]
    for event, count in stats["byEvent"].items():
        lines.append(f"  {event:<20} {count}")
    _emit(stats, as_json=args.json, text="\n".join(lines))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns a process exit code."""
    args = _build_parser().parse_args(argv)

    handlers = {
        "roster": _cmd_roster,
        "plan": _cmd_plan,
        "board": _cmd_board,
        "comms": _cmd_comms,
        "integrations": _cmd_integrations,
        "telemetry": _cmd_telemetry,
    }

    try:
        if args.command == "approve":
            return _cmd_gate(args, approve=True)
        if args.command == "reject":
            return _cmd_gate(args, approve=False)
        return handlers[args.command](args)
    except (RosterError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
