"""Company work items on the shared `work_items` table.

The board is not private to this runtime — `scripts/work-items.js` and the
control pane read the same rows. These tests pin the parts of that contract the
Node side depends on: the column set, the status vocabulary, and the metadata
keys `classifyAssignee` looks for.
"""

import json
import sqlite3

import pytest

from company.board import (
    COMPANY_SOURCE,
    IN_FLIGHT_STATUSES,
    Board,
    CompanyStatus,
    WorkItem,
    blocker_for,
    db_status_for,
)

# Status buckets recognized by normalizeWorkItemStatus in
# scripts/lib/control-pane/state.js. A value outside these silently becomes
# 'ready', which would make an ungated proposal look startable.
NODE_DONE = {"done", "closed", "resolved", "merged", "cancelled"}
NODE_BLOCKED = {"blocked", "needs-review", "failed", "stalled"}
NODE_RUNNING = {"running", "in-progress", "active", "working"}


def node_kanban_state(db_status):
    """Reimplementation of normalizeWorkItemStatus, for contract assertions."""
    normalized = str(db_status).strip().lower()
    if normalized in NODE_DONE:
        return "done"
    if normalized in NODE_BLOCKED:
        return "blocked"
    if normalized in NODE_RUNNING:
        return "running"
    return "ready"


def make_item(**overrides):
    defaults = {
        "id": "plan-1-t1",
        "title": "Draft the post",
        "role": "longform-writer",
        "capability": "longform",
        "plan_id": "plan-1",
    }
    defaults.update(overrides)
    return WorkItem(**defaults)


@pytest.fixture
def board(tmp_path):
    instance = Board(tmp_path / "state.db")
    instance.ensure_schema()
    return instance


class TestStatusMapping:
    def test_proposed_is_blocked_on_the_gate(self):
        # Proposed work is genuinely not startable, so it must not render as
        # 'ready' on the existing kanban.
        assert db_status_for(CompanyStatus.PROPOSED) == "blocked"
        assert blocker_for(CompanyStatus.PROPOSED) == "awaiting-gate"
        assert node_kanban_state(db_status_for(CompanyStatus.PROPOSED)) == "blocked"

    def test_returned_is_blocked_with_its_own_reason(self):
        assert blocker_for(CompanyStatus.RETURNED) == "qa-returned"
        assert node_kanban_state(db_status_for(CompanyStatus.RETURNED)) == "blocked"

    @pytest.mark.parametrize(
        "status,expected",
        [
            (CompanyStatus.PROPOSED, "blocked"),
            (CompanyStatus.READY, "ready"),
            (CompanyStatus.RUNNING, "running"),
            (CompanyStatus.DONE, "done"),
            (CompanyStatus.RETURNED, "blocked"),
            (CompanyStatus.REJECTED, "done"),
        ],
    )
    def test_every_status_lands_in_the_intended_node_bucket(self, status, expected):
        assert node_kanban_state(db_status_for(status)) == expected

    def test_ready_only_counts_as_in_flight_when_actually_startable(self):
        assert CompanyStatus.PROPOSED not in IN_FLIGHT_STATUSES
        assert CompanyStatus.DONE not in IN_FLIGHT_STATUSES
        assert CompanyStatus.READY in IN_FLIGHT_STATUSES


class TestMetadataContract:
    def test_assignee_kind_marks_company_work_as_agent_owned(self):
        # classifyAssignee reads metadata.assigneeKind; the Node reader camelCases
        # our snake_case key. Without it, a role id like 'content-lead' would be
        # classified as a human owner.
        assert make_item().metadata()["assignee_kind"] == "agent"

    def test_metadata_carries_the_company_lifecycle(self):
        metadata = make_item(status=CompanyStatus.RUNNING).metadata()
        assert metadata["company_status"] == "running"
        assert metadata["company_role"] == "longform-writer"
        assert metadata["plan_id"] == "plan-1"
        assert metadata["capability"] == "longform"

    def test_blocker_present_only_when_the_status_implies_one(self):
        assert "blocker" in make_item(status=CompanyStatus.PROPOSED).metadata()
        assert "blocker" not in make_item(status=CompanyStatus.READY).metadata()

    def test_extra_fields_are_merged(self):
        metadata = make_item(extra={"goal": "ship it"}).metadata()
        assert metadata["goal"] == "ship it"

    def test_metadata_is_valid_json_for_the_column_check(self):
        # The column carries CHECK (json_valid(metadata)).
        assert json.loads(make_item().to_row()[10])


class TestPersistence:
    def test_schema_matches_the_state_store_columns(self, board):
        with sqlite3.connect(board.db_path) as connection:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(work_items)")]
        assert columns == [
            "id",
            "source",
            "source_id",
            "title",
            "status",
            "priority",
            "url",
            "owner",
            "repo_root",
            "session_id",
            "metadata",
            "created_at",
            "updated_at",
        ]

    def test_rows_are_tagged_with_the_company_source(self, board):
        board.upsert(make_item())
        with sqlite3.connect(board.db_path) as connection:
            source, owner = connection.execute("SELECT source, owner FROM work_items").fetchone()
        assert source == COMPANY_SOURCE
        assert owner == "longform-writer"

    def test_round_trip(self, board):
        board.upsert(make_item(depends_on=("plan-1-t0",), deliverable="A post"))
        stored = board.get("plan-1-t1")
        assert stored.title == "Draft the post"
        assert stored.role == "longform-writer"
        assert stored.depends_on == ("plan-1-t0",)
        assert stored.deliverable == "A post"
        assert stored.status is CompanyStatus.PROPOSED

    def test_upsert_replaces_rather_than_duplicating(self, board):
        board.upsert(make_item())
        board.upsert(make_item(title="Renamed"))
        items = board.list_items()
        assert len(items) == 1
        assert items[0].title == "Renamed"

    def test_reads_tolerate_a_missing_table(self, tmp_path):
        # Querying the board before anything has written to it is normal; the
        # Node reader guards this with tableExists and returns nothing.
        fresh = Board(tmp_path / "empty.db")
        assert fresh.list_items() == []
        assert fresh.counts_by_role() == {}
        assert fresh.plan_ids() == []

    def test_get_returns_none_for_unknown_id(self, board):
        assert board.get("nope") is None

    def test_upsert_many_with_no_items(self, board):
        assert board.upsert_many([]) == 0


class TestQueries:
    @pytest.fixture
    def populated(self, board):
        board.upsert_many(
            [
                make_item(id="plan-1-t1", role="scriptwriter", plan_id="plan-1", status=CompanyStatus.READY),
                make_item(id="plan-1-t2", role="qa-editor", plan_id="plan-1", status=CompanyStatus.PROPOSED),
                make_item(id="plan-2-t1", role="scriptwriter", plan_id="plan-2", status=CompanyStatus.DONE),
            ]
        )
        return board

    def test_filter_by_plan(self, populated):
        assert len(populated.list_items(plan_id="plan-1")) == 2

    def test_filter_by_role(self, populated):
        assert len(populated.list_items(role="scriptwriter")) == 2

    def test_filter_by_status(self, populated):
        assert [item.id for item in populated.list_items(status=CompanyStatus.READY)] == ["plan-1-t1"]

    def test_counts_by_role_excludes_proposed_and_done(self, populated):
        # Only READY here: the proposed item is gated, the done one is finished.
        assert populated.counts_by_role() == {"scriptwriter": 1}

    def test_plan_ids(self, populated):
        assert set(populated.plan_ids()) == {"plan-1", "plan-2"}

    def test_set_status_moves_an_item(self, populated):
        moved = populated.set_status("plan-1-t2", CompanyStatus.READY)
        assert moved.status is CompanyStatus.READY
        assert populated.get("plan-1-t2").status is CompanyStatus.READY

    def test_set_status_on_unknown_id(self, populated):
        assert populated.set_status("nope", CompanyStatus.READY) is None

    def test_summarize_counts_every_status(self, populated):
        summary = populated.summarize()
        assert summary["total"] == 3
        assert summary["byStatus"]["ready"] == 1
        assert summary["byStatus"]["proposed"] == 1
        assert summary["byStatus"]["running"] == 0


class TestForeignEdits:
    def test_status_falls_back_to_the_db_column(self, board):
        # scripts/work-items.js can move a card without knowing about our
        # metadata; the item must still load rather than be dropped.
        board.upsert(make_item())
        with sqlite3.connect(board.db_path) as connection:
            connection.execute(
                "UPDATE work_items SET status = 'running', metadata = ? WHERE id = ?",
                (json.dumps({"company_role": "longform-writer"}), "plan-1-t1"),
            )
        assert board.get("plan-1-t1").status is CompanyStatus.RUNNING

    def test_unparseable_metadata_does_not_raise(self, board):
        board.upsert(make_item())
        with sqlite3.connect(board.db_path) as connection:
            connection.execute("UPDATE work_items SET metadata = '{}' WHERE id = ?", ("plan-1-t1",))
        assert board.get("plan-1-t1") is not None
