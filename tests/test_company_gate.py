"""The human approval gate.

The single property these tests exist to protect: a proposed plan starts
nothing until a human approves it.
"""

import pytest

from company.board import Board, CompanyStatus
from company.bus import Bus
from company.gate import Gate, GateError
from company.orchestrator import Orchestrator, session_for
from company.roster import load_roster
from company.telemetry import Telemetry


@pytest.fixture
def company(tmp_path):
    roster = load_roster()
    board = Board(tmp_path / "state.db")
    bus = Bus(tmp_path / "ecc2.db")
    telemetry = Telemetry(tmp_path / "events.jsonl")
    orchestrator = Orchestrator(roster=roster, board=board, bus=bus, telemetry=telemetry)
    gate = Gate(roster=roster, board=board, bus=bus, telemetry=telemetry)
    return orchestrator, gate


@pytest.fixture
def proposed(company):
    orchestrator, gate = company
    plan = orchestrator.plan("Ship a launch video and a longform post", use_llm=False)
    orchestrator.dispatch(plan)
    return orchestrator, gate, plan


class TestGateOwner:
    def test_owner_comes_from_the_roster(self, company):
        _, gate = company
        assert gate.owner == "ceo"

    def test_non_owner_cannot_approve(self, proposed):
        _, gate, plan = proposed
        with pytest.raises(GateError, match="Only 'ceo'"):
            gate.approve(plan.id, actor="scriptwriter")

    def test_non_owner_cannot_reject(self, proposed):
        _, gate, plan = proposed
        with pytest.raises(GateError, match="Only 'ceo'"):
            gate.reject(plan.id, actor="chief")

    def test_rejected_attempt_leaves_work_proposed(self, proposed):
        orchestrator, gate, plan = proposed
        with pytest.raises(GateError):
            gate.approve(plan.id, actor="chief")
        items = orchestrator.board.list_items(plan_id=plan.id)
        assert all(item.status is CompanyStatus.PROPOSED for item in items)


class TestBeforeApproval:
    def test_nothing_is_ready(self, proposed):
        orchestrator, _, plan = proposed
        assert orchestrator.board.list_items(plan_id=plan.id, status=CompanyStatus.READY) == []

    def test_no_capacity_is_consumed(self, proposed):
        orchestrator, _, _ = proposed
        assert orchestrator.board.counts_by_role() == {}

    def test_pending_lists_the_proposal(self, proposed):
        _, gate, plan = proposed
        assert len(gate.pending(plan.id)) == len(plan.routed)


class TestApproval:
    def test_promotes_every_item_to_ready(self, proposed):
        orchestrator, gate, plan = proposed
        decision = gate.approve(plan.id)

        assert decision.decision == "approved"
        assert decision.actor == "ceo"
        items = orchestrator.board.list_items(plan_id=plan.id)
        assert all(item.status is CompanyStatus.READY for item in items)

    def test_clears_the_gate_blocker(self, proposed):
        orchestrator, gate, plan = proposed
        gate.approve(plan.id)
        for item in orchestrator.board.list_items(plan_id=plan.id):
            assert "blocker" not in item.metadata()

    def test_approved_work_consumes_capacity(self, proposed):
        orchestrator, gate, plan = proposed
        gate.approve(plan.id)
        assert orchestrator.board.counts_by_role()

    def test_refreshes_updated_at(self, proposed):
        orchestrator, gate, plan = proposed
        before = {item.id: item.updated_at for item in orchestrator.board.list_items(plan_id=plan.id)}
        gate.approve(plan.id)
        after = {item.id: item.updated_at for item in orchestrator.board.list_items(plan_id=plan.id)}
        assert all(after[item_id] >= before[item_id] for item_id in before)

    def test_notifies_each_assigned_role(self, proposed):
        orchestrator, gate, plan = proposed
        before = len(orchestrator.bus.feed(limit=100))
        gate.approve(plan.id)

        messages = orchestrator.bus.feed(limit=100)
        approvals = [message for message in messages if message.from_session == session_for("ceo")]
        assert len(messages) == before + len(plan.routed)
        assert len(approvals) == len(plan.routed)
        assert all("approved plan=" in message.envelope.payload["context"] for message in approvals)

    def test_approving_twice_raises(self, proposed):
        _, gate, plan = proposed
        gate.approve(plan.id)
        with pytest.raises(GateError, match="No proposed work items"):
            gate.approve(plan.id)

    def test_unknown_plan_raises(self, company):
        _, gate = company
        with pytest.raises(GateError, match="No proposed work items"):
            gate.approve("plan-does-not-exist")

    def test_telemetry_records_the_decision(self, proposed):
        orchestrator, gate, plan = proposed
        gate.approve(plan.id)
        assert any(record["event"] == "plan_approved" for record in orchestrator.telemetry.read())


class TestRejection:
    def test_marks_items_rejected(self, proposed):
        orchestrator, gate, plan = proposed
        decision = gate.reject(plan.id, reason="out of scope")

        assert decision.decision == "rejected"
        items = orchestrator.board.list_items(plan_id=plan.id)
        assert all(item.status is CompanyStatus.REJECTED for item in items)

    def test_records_the_reason(self, proposed):
        orchestrator, gate, plan = proposed
        gate.reject(plan.id, reason="out of scope")
        items = orchestrator.board.list_items(plan_id=plan.id)
        assert all(item.extra.get("gate_reason") == "out of scope" for item in items)

    def test_rejected_work_consumes_no_capacity(self, proposed):
        orchestrator, gate, plan = proposed
        gate.reject(plan.id)
        assert orchestrator.board.counts_by_role() == {}

    def test_rejection_sends_no_handoffs(self, proposed):
        orchestrator, gate, plan = proposed
        before = len(orchestrator.bus.feed(limit=100))
        gate.reject(plan.id)
        assert len(orchestrator.bus.feed(limit=100)) == before


class TestIsolation:
    def test_approving_one_plan_leaves_another_proposed(self, company):
        orchestrator, gate = company
        first = orchestrator.plan("Write a longform post", use_llm=False)
        orchestrator.dispatch(first)
        second = orchestrator.plan("Make a short video script", use_llm=False)
        orchestrator.dispatch(second)

        gate.approve(first.id)

        assert all(
            item.status is CompanyStatus.PROPOSED
            for item in orchestrator.board.list_items(plan_id=second.id)
        )
