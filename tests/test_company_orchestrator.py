"""Decomposition, routing, and dispatch."""

import pytest

from company.board import Board, CompanyStatus
from company.bus import Bus, TaskPriority
from company.orchestrator import Orchestrator, Task, decompose_rule_based, session_for
from company.roster import load_roster
from company.telemetry import Telemetry


@pytest.fixture
def orchestrator(tmp_path):
    return Orchestrator(
        roster=load_roster(),
        board=Board(tmp_path / "state.db"),
        bus=Bus(tmp_path / "ecc2.db"),
        telemetry=Telemetry(tmp_path / "events.jsonl"),
    )


class TestRuleBasedDecomposition:
    def test_is_deterministic(self):
        goal = "Ship a launch video and a longform post"
        assert [task.title for task in decompose_rule_based(goal)] == [
            task.title for task in decompose_rule_based(goal)
        ]

    def test_content_work_always_starts_with_research(self):
        tasks = decompose_rule_based("Write a longform post about X")
        assert tasks[0].capability == "research"
        assert tasks[1].depends_on == (tasks[0].id,)

    def test_every_draft_gets_a_quality_gate(self):
        tasks = decompose_rule_based("Ship a video script and a longform article")
        drafts = [task for task in tasks if task.capability in {"script", "longform"}]
        gates = [task for task in tasks if task.capability == "quality_gate"]
        assert len(drafts) == 2
        assert len(gates) == 2
        # Each gate depends on exactly the draft it reviews.
        assert {gate.depends_on[0] for gate in gates} == {draft.id for draft in drafts}

    def test_detects_video_work(self):
        assert any(task.capability == "script" for task in decompose_rule_based("Make a TikTok video"))

    def test_detects_lead_generation(self):
        assert any(task.capability == "lead_gen" for task in decompose_rule_based("Build an outreach list of prospects"))

    def test_detects_design_work(self):
        assert any(task.capability == "design" for task in decompose_rule_based("Design a thumbnail for the video"))

    def test_unmatched_goal_falls_back_to_clarification(self):
        tasks = decompose_rule_based("Do the thing")
        assert len(tasks) == 1
        assert tasks[0].capability == "research"

    def test_urgency_raises_priority(self):
        assert decompose_rule_based("urgent: write a post")[0].priority is TaskPriority.HIGH
        assert decompose_rule_based("write a post")[0].priority is TaskPriority.NORMAL

    def test_task_ids_are_sequential(self):
        tasks = decompose_rule_based("Research and write a longform post with a video")
        assert [task.id for task in tasks] == [f"t{index + 1}" for index in range(len(tasks))]

    def test_dependencies_only_point_backwards(self):
        tasks = decompose_rule_based("Research, script, and write a longform post, then schedule it")
        seen = set()
        for task in tasks:
            assert all(dependency in seen for dependency in task.depends_on)
            seen.add(task.id)


class TestDecomposeWithoutLlm:
    def test_no_provider_configured_uses_rule_based(self, orchestrator, monkeypatch):
        monkeypatch.delenv("LLM_PROVIDER", raising=False)
        tasks = orchestrator.decompose("Write a longform post")
        assert [task.title for task in tasks] == [task.title for task in decompose_rule_based("Write a longform post")]

    def test_llm_can_be_forced_off(self, orchestrator, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER", "claude")
        tasks = orchestrator.decompose("Write a longform post", use_llm=False)
        assert tasks[0].capability == "research"

    def test_llm_failure_falls_back_rather_than_raising(self, orchestrator, monkeypatch):
        # A configured-but-unusable provider must not break planning.
        monkeypatch.setenv("LLM_PROVIDER", "definitely-not-a-provider")
        monkeypatch.setenv("ECC_COMPANY_LLM", "1")
        tasks = orchestrator.decompose("Write a longform post")
        assert tasks
        assert tasks[0].capability == "research"


class TestRouting:
    def test_routes_by_capability(self, orchestrator):
        assignment = orchestrator.route(Task("t1", "Draft", "longform", "A post"))
        assert assignment.role == "longform-writer"

    def test_quality_gate_routes_to_the_gate_role(self, orchestrator):
        assignment = orchestrator.route(Task("t1", "Review", "quality_gate", "Findings"))
        assert assignment.role == "qa-editor"

    def test_unknown_capability_is_unroutable(self, orchestrator):
        assignment = orchestrator.route(Task("t1", "Do", "underwater_basket_weaving", "?"))
        assert assignment.role is None
        assert "no role advertises" in assignment.reason

    def test_capability_only_held_by_the_root_is_unreachable(self, orchestrator):
        # 'approve' belongs to the CEO, who is above the orchestrator. The Chief
        # cannot assign work upward.
        assignment = orchestrator.route(Task("t1", "Approve", "approve", "Decision"))
        assert assignment.role is None
        assert "unreachable" in assignment.reason

    def test_respects_max_concurrent(self, orchestrator):
        limit = orchestrator.roster.get("longform-writer").max_concurrent
        assignment = orchestrator.route(Task("t1", "Draft", "longform", "A post"), {"longform-writer": limit})
        assert assignment.role is None
        assert "saturated" in assignment.reason

    def test_below_the_limit_still_routes(self, orchestrator):
        limit = orchestrator.roster.get("longform-writer").max_concurrent
        assignment = orchestrator.route(Task("t1", "Draft", "longform", "A post"), {"longform-writer": limit - 1})
        assert assignment.role == "longform-writer"

    def test_reachable_roles_exclude_the_ceo(self, orchestrator):
        reachable = orchestrator.reachable_roles()
        assert "ceo" not in reachable
        assert {"content-lead", "scriptwriter", "qa-editor", "design-ops"} <= reachable


class TestPlan:
    def test_plan_routes_every_task(self, orchestrator):
        plan = orchestrator.plan("Ship a launch video and a longform post", use_llm=False)
        assert plan.assignments
        assert not plan.unroutable
        assert len(plan.routed) == len(plan.assignments)

    def test_plan_id_is_stamped_and_prefixed(self, orchestrator):
        plan = orchestrator.plan("Write a post", use_llm=False)
        assert plan.id.startswith("plan-")
        assert plan.created_at

    def test_empty_goal_rejected(self, orchestrator):
        with pytest.raises(ValueError, match="must not be empty"):
            orchestrator.plan("   ")

    def test_plan_does_not_over_assign_within_one_pass(self, orchestrator):
        # Four drafts against a scriptwriter limit of 2: the plan must report the
        # overflow rather than assigning past capacity.
        limit = orchestrator.roster.get("scriptwriter").max_concurrent
        tasks = [Task(f"t{index}", "Draft", "script", "A script") for index in range(limit + 2)]
        load = {}
        routed = []
        for task in tasks:
            assignment = orchestrator.route(task, load)
            if assignment.role:
                load[assignment.role] = load.get(assignment.role, 0) + 1
                routed.append(assignment)
        assert len(routed) == limit

    def test_to_dict_is_json_shaped(self, orchestrator):
        payload = orchestrator.plan("Write a longform post", use_llm=False).to_dict()
        assert payload["taskCount"] == payload["routedCount"] + payload["unroutableCount"]
        assert all("role" in task for task in payload["tasks"])


class TestDispatch:
    def test_writes_proposed_items_only(self, orchestrator):
        plan = orchestrator.plan("Ship a launch video and a longform post", use_llm=False)
        items = orchestrator.dispatch(plan)

        assert items
        assert all(item.status is CompanyStatus.PROPOSED for item in items)
        assert orchestrator.board.list_items(status=CompanyStatus.READY) == []

    def test_dispatched_items_do_not_consume_capacity(self, orchestrator):
        # Proposed work is gated, so it must not make roles look saturated.
        orchestrator.dispatch(orchestrator.plan("Write a longform post", use_llm=False))
        assert orchestrator.board.counts_by_role() == {}

    def test_item_ids_namespace_by_plan(self, orchestrator):
        plan = orchestrator.plan("Write a longform post", use_llm=False)
        items = orchestrator.dispatch(plan)
        assert all(item.id.startswith(f"{plan.id}-") for item in items)

    def test_dependencies_are_rewritten_to_item_ids(self, orchestrator):
        plan = orchestrator.plan("Write a longform post", use_llm=False)
        items = orchestrator.dispatch(plan)
        dependent = next(item for item in items if item.depends_on)
        assert all(dependency.startswith(f"{plan.id}-") for dependency in dependent.depends_on)

    def test_sends_a_handoff_per_assigned_role(self, orchestrator):
        plan = orchestrator.plan("Ship a launch video and a longform post", use_llm=False)
        items = orchestrator.dispatch(plan)

        messages = orchestrator.bus.feed(limit=50)
        assert len(messages) == len(items)
        assert all(message.msg_type == "task_handoff" for message in messages)
        assert all(message.from_session == session_for("chief") for message in messages)

    def test_handoff_context_links_back_to_the_item(self, orchestrator):
        plan = orchestrator.plan("Write a longform post", use_llm=False)
        orchestrator.dispatch(plan)
        context = orchestrator.bus.feed()[0].envelope.payload["context"]
        assert f"plan={plan.id}" in context
        assert "item=" in context

    def test_role_addresses_are_namespaced(self):
        assert session_for("qa-editor") == "company:qa-editor"

    def test_dispatch_is_idempotent_for_the_same_plan(self, orchestrator):
        plan = orchestrator.plan("Write a longform post", use_llm=False)
        orchestrator.dispatch(plan)
        orchestrator.dispatch(plan)
        # Item ids are derived from the plan, so a repeat upserts rather than
        # duplicating the board.
        assert len(orchestrator.board.list_items(plan_id=plan.id)) == len(plan.routed)

    def test_telemetry_records_the_proposal(self, orchestrator):
        plan = orchestrator.plan("Write a longform post", use_llm=False)
        orchestrator.dispatch(plan)
        events = [record["event"] for record in orchestrator.telemetry.read()]
        assert "plan_proposed" in events
        assert "task_routed" in events
