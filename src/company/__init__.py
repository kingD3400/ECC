"""ECC Agent Company — roles, orchestration, and comms.

A company layer over infrastructure that already exists in this repo: the ecc2
``messages`` table is the bus, the ECC state store's ``work_items`` table is the
board, and the control pane is the monitor. Nothing here reimplements those.
"""

from company.board import Board, CompanyStatus, WorkItem
from company.bus import Bus, Envelope, Message, TaskPriority
from company.gate import Gate, GateDecision, GateError
from company.orchestrator import Assignment, Orchestrator, Plan, Task
from company.roster import Company, Role, Roster, RosterError, load_roster
from company.telemetry import Telemetry

__version__ = "0.1.0"

__all__ = (
    "Assignment",
    "Board",
    "Bus",
    "Company",
    "CompanyStatus",
    "Envelope",
    "Gate",
    "GateDecision",
    "GateError",
    "Message",
    "Orchestrator",
    "Plan",
    "Role",
    "Roster",
    "RosterError",
    "Task",
    "TaskPriority",
    "Telemetry",
    "WorkItem",
    "load_roster",
)
