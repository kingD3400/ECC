"""Roster loading, validation, and delegation rules."""

import pytest
import yaml

from company.paths import roster_path
from company.roster import (
    RosterError,
    format_org_chart,
    load_roster,
    parse_roster,
    role_load,
)


def minimal_roster(**overrides):
    """A small valid roster; callers mutate it to build invalid cases."""
    document = {
        "version": 1,
        "company": {"name": "Test Co", "gate_owner": "boss", "orchestrator": "mid"},
        "roles": {
            "boss": {
                "title": "Boss",
                "reports_to": None,
                "capabilities": ["approve"],
                "may_delegate_to": ["mid"],
                "max_concurrent": 2,
            },
            "mid": {
                "title": "Middle",
                "reports_to": "boss",
                "capabilities": ["route"],
                "may_delegate_to": ["worker"],
                "max_concurrent": 3,
            },
            "worker": {
                "title": "Worker",
                "reports_to": "mid",
                "capabilities": ["write"],
                "max_concurrent": 1,
            },
            "auditor": {
                "title": "Auditor",
                "reports_to": "boss",
                "capabilities": ["review"],
                "gate": True,
                "max_concurrent": 4,
            },
        },
    }
    document.update(overrides)
    return document


def parse(document):
    return parse_roster(document, check_agent_files=False)


class TestShippedRoster:
    def test_repo_roster_loads_and_validates(self):
        roster = load_roster()
        assert len(roster) >= 7
        assert roster.company.gate_owner in roster
        assert roster.company.orchestrator in roster

    def test_every_referenced_agent_file_exists(self):
        # check_agent_files=True is the assertion: it raises if a role points at
        # an agents/<name>.md that is not there.
        roster = load_roster(check_agent_files=True)
        assert any(role.agent for role in roster)

    def test_roster_yaml_matches_schema_shape(self):
        raw = yaml.safe_load(roster_path().read_text(encoding="utf-8"))
        assert set(raw) == {"version", "company", "roles"}
        for role_id, role in raw["roles"].items():
            assert "title" in role, role_id
            assert "reports_to" in role, role_id
            assert role["capabilities"], role_id

    def test_qa_editor_holds_the_only_content_gate(self):
        roster = load_roster()
        assert [role.id for role in roster.gate_roles()] == ["qa-editor"]


class TestHierarchy:
    def test_reports_chain_runs_to_root(self):
        roster = parse(minimal_roster())
        assert roster.reports_chain("worker") == ["worker", "mid", "boss"]

    def test_root_is_the_role_with_no_manager(self):
        assert parse(minimal_roster()).root.id == "boss"

    def test_direct_reports(self):
        roster = parse(minimal_roster())
        assert roster.direct_reports("boss") == ["mid", "auditor"]
        assert roster.direct_reports("worker") == []

    def test_org_edges_exclude_the_root(self):
        edges = parse(minimal_roster()).org_edges()
        assert ("boss", "mid") in edges
        assert all(manager is not None for manager, _ in edges)


class TestDelegation:
    def test_direct_delegation_allowed(self):
        assert parse(minimal_roster()).can_delegate("mid", "worker") is True

    def test_cross_branch_delegation_denied(self):
        # 'auditor' is not in mid's may_delegate_to, even though both report up
        # to the same root. Sharing a manager is not permission.
        assert parse(minimal_roster()).can_delegate("mid", "auditor") is False

    def test_reaching_past_a_lead_is_denied(self):
        assert parse(minimal_roster()).can_delegate("boss", "worker") is False

    def test_delegation_closure_is_transitive(self):
        assert parse(minimal_roster()).delegation_closure("boss") == {"mid", "worker"}

    def test_delegating_to_unknown_role_raises(self):
        with pytest.raises(KeyError):
            parse(minimal_roster()).can_delegate("mid", "nobody")


class TestCapabilities:
    def test_roles_with_capability(self):
        roster = parse(minimal_roster())
        assert [role.id for role in roster.roles_with_capability("write")] == ["worker"]
        assert roster.roles_with_capability("nonexistent") == []

    def test_capabilities_collects_every_tag(self):
        assert parse(minimal_roster()).capabilities() == {"approve", "route", "write", "review"}


class TestValidation:
    def test_two_roots_rejected(self):
        document = minimal_roster()
        document["roles"]["mid"]["reports_to"] = None
        with pytest.raises(RosterError, match="exactly one root"):
            parse(document)

    def test_no_root_rejected(self):
        document = minimal_roster()
        document["roles"]["boss"]["reports_to"] = "worker"
        with pytest.raises(RosterError):
            parse(document)

    def test_unknown_manager_rejected(self):
        document = minimal_roster()
        document["roles"]["worker"]["reports_to"] = "ghost"
        with pytest.raises(RosterError, match="unknown role"):
            parse(document)

    def test_unknown_delegate_rejected(self):
        document = minimal_roster()
        document["roles"]["mid"]["may_delegate_to"] = ["ghost"]
        with pytest.raises(RosterError, match="unknown role"):
            parse(document)

    def test_self_delegation_rejected(self):
        document = minimal_roster()
        document["roles"]["mid"]["may_delegate_to"] = ["mid"]
        with pytest.raises(RosterError, match="itself"):
            parse(document)

    def test_gate_owner_must_exist(self):
        document = minimal_roster()
        document["company"]["gate_owner"] = "ghost"
        with pytest.raises(RosterError, match="gate_owner"):
            parse(document)

    def test_orchestrator_must_exist(self):
        document = minimal_roster()
        document["company"]["orchestrator"] = "ghost"
        with pytest.raises(RosterError, match="orchestrator"):
            parse(document)

    def test_role_without_capabilities_rejected(self):
        document = minimal_roster()
        document["roles"]["worker"]["capabilities"] = []
        with pytest.raises(RosterError, match="at least one capability"):
            parse(document)

    def test_zero_max_concurrent_rejected(self):
        document = minimal_roster()
        document["roles"]["worker"]["max_concurrent"] = 0
        with pytest.raises(RosterError, match="max_concurrent"):
            parse(document)

    def test_missing_version_rejected(self):
        document = minimal_roster()
        del document["version"]
        with pytest.raises(RosterError, match="version"):
            parse(document)

    def test_missing_reports_to_key_rejected(self):
        # Absent is different from null: null means root, absent means the
        # author forgot to say.
        document = minimal_roster()
        del document["roles"]["worker"]["reports_to"]
        with pytest.raises(RosterError, match="reports_to"):
            parse(document)

    def test_agent_file_reference_checked_when_requested(self):
        document = minimal_roster()
        document["roles"]["worker"]["agent"] = "definitely-not-an-agent"
        with pytest.raises(RosterError, match="missing agent files"):
            parse_roster(document, check_agent_files=True)

    def test_missing_roster_file_raises(self, tmp_path):
        with pytest.raises(RosterError, match="not found"):
            load_roster(tmp_path / "nope.yaml")


class TestPresentation:
    def test_org_chart_indents_by_depth(self):
        chart = format_org_chart(parse(minimal_roster()))
        lines = chart.splitlines()
        assert lines[0].startswith("boss")
        assert any(line.startswith("    worker") for line in lines)
        assert any("[gate]" in line for line in lines)

    def test_role_load_flags_saturation(self):
        roster = parse(minimal_roster())
        load = {entry["id"]: entry for entry in role_load(roster, {"worker": 1, "mid": 1})}
        assert load["worker"]["saturated"] is True
        assert load["mid"]["saturated"] is False
        assert load["auditor"]["inFlight"] == 0

    def test_to_dict_is_json_shaped(self):
        payload = parse(minimal_roster()).to_dict()
        assert payload["company"]["gateOwner"] == "boss"
        assert {role["id"] for role in payload["roles"]} == {"boss", "mid", "worker", "auditor"}
        assert {"from": "boss", "to": "mid"} in payload["edges"]
