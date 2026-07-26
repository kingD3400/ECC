"""Inter-agent comms, and the envelope contract shared with Rust and Node.

The `messages` table is read by three runtimes. These tests pin the wire format
in two ways: byte-equality against literal expected JSON, and a structural check
parsed out of `ecc2/src/comms/mod.rs` so a rename on the Rust side fails here
rather than silently producing rows the TUI cannot parse.
"""

import json
import re
import sqlite3

import pytest

from company.bus import _VARIANT_TO_MSG_TYPE as VARIANT_TO_MSG_TYPE
from company.bus import (
    MSG_TYPES,
    Bus,
    TaskPriority,
    completed,
    conflict,
    decode,
    preview,
    query,
    response,
    task_handoff,
)
from company.paths import repo_root

RUST_COMMS = "ecc2/src/comms/mod.rs"


def rust_enum_variants():
    """Variant name -> ordered field names, parsed from the Rust MessageType enum.

    serde emits fields in declaration order, so field order here is the wire
    order the Python encoder has to reproduce.
    """
    source = (repo_root() / RUST_COMMS).read_text(encoding="utf-8")
    body = re.search(r"pub enum MessageType \{(.*?)\n\}", source, re.S)
    assert body, "MessageType enum not found in the Rust source"

    variants: dict[str, list[str]] = {}
    current: str | None = None
    for raw in body.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("///") or line.startswith("#["):
            continue

        opening = re.match(r"^([A-Z]\w*)\s*\{(.*)$", line)
        if opening:
            current = opening.group(1)
            variants[current] = [match.group(1) for match in re.finditer(r"(\w+)\s*:", opening.group(2))]
            if "}" in opening.group(2):
                current = None
            continue

        if current is not None:
            if line.startswith("}"):
                current = None
                continue
            field = re.match(r"^(\w+)\s*:", line)
            if field:
                variants[current].append(field.group(1))
    return variants


def rust_msg_type_names():
    """Variant name -> msg_type discriminator, parsed from `message_type_name`."""
    source = (repo_root() / RUST_COMMS).read_text(encoding="utf-8")
    body = re.search(r"pub fn message_type_name.*?\{(.*?)\n\}", source, re.S)
    assert body, "message_type_name not found in the Rust source"
    return dict(re.findall(r"MessageType::(\w+)\s*\{[^}]*\}\s*=>\s*\"([\w_]+)\"", body.group(1)))


class TestRustContract:
    def test_variant_set_matches_rust(self):
        assert set(rust_enum_variants()) == set(VARIANT_TO_MSG_TYPE)

    def test_msg_type_discriminators_match_rust(self):
        assert rust_msg_type_names() == VARIANT_TO_MSG_TYPE

    @pytest.mark.parametrize(
        "envelope",
        [
            task_handoff("t", "c"),
            query("q"),
            response("a"),
            completed("s", ["f"]),
            conflict("f", "d"),
        ],
    )
    def test_payload_field_order_matches_rust_declaration_order(self, envelope):
        expected = rust_enum_variants()[envelope.variant]
        assert list(envelope.payload) == expected

    def test_priority_values_match_rust_snake_case(self):
        source = (repo_root() / RUST_COMMS).read_text(encoding="utf-8")
        block = re.search(r"pub enum TaskPriority \{(.*?)\n\}", source, re.S)
        assert block
        rust_names = re.findall(r"^\s*(\w+),", block.group(1), re.M)
        # TaskPriority carries rename_all = "snake_case" on the Rust side.
        assert {name.lower() for name in rust_names} == {member.value for member in TaskPriority}


class TestEncoding:
    def test_task_handoff_bytes(self):
        assert task_handoff("Write the post", "plan=p1").encode() == (
            '{"TaskHandoff":{"task":"Write the post","context":"plan=p1","priority":"normal"}}'
        )

    def test_task_handoff_priority_is_serialized(self):
        assert task_handoff("x", "y", TaskPriority.CRITICAL).encode() == (
            '{"TaskHandoff":{"task":"x","context":"y","priority":"critical"}}'
        )

    def test_query_bytes(self):
        assert query("Where are the sources?").encode() == '{"Query":{"question":"Where are the sources?"}}'

    def test_response_bytes(self):
        assert response("In the brief").encode() == '{"Response":{"answer":"In the brief"}}'

    def test_completed_bytes(self):
        assert completed("Shipped", ["a.md", "b.md"]).encode() == (
            '{"Completed":{"summary":"Shipped","files_changed":["a.md","b.md"]}}'
        )

    def test_conflict_bytes(self):
        assert conflict("a.md", "both editing").encode() == (
            '{"Conflict":{"file":"a.md","description":"both editing"}}'
        )

    def test_encoding_is_compact(self):
        # serde_json::to_string emits no whitespace; a pretty-printed body would
        # still parse but would not byte-match rows written by the Rust side.
        assert " " not in task_handoff("a", "b").encode()

    def test_msg_type_mapping(self):
        assert task_handoff("a").msg_type == "task_handoff"
        assert conflict("a", "b").msg_type == "conflict"
        assert set(MSG_TYPES) == set(VARIANT_TO_MSG_TYPE.values())


class TestDecoding:
    @pytest.mark.parametrize(
        "envelope",
        [task_handoff("t", "c", "high"), query("q"), response("a"), completed("s", ["f"]), conflict("f", "d")],
    )
    def test_round_trip(self, envelope):
        decoded = decode(envelope.encode())
        assert decoded is not None
        assert decoded.variant == envelope.variant
        assert decoded.payload == envelope.payload

    @pytest.mark.parametrize("content", ["not json", "", "[1,2]", '{"Unknown":{}}', '{"a":1,"b":2}', '{"Query":"str"}'])
    def test_unparseable_bodies_decode_to_none(self, content):
        # The table also carries plain-text messages from other tools; those must
        # not raise, matching comms::parse in Rust.
        assert decode(content) is None

    def test_preview_falls_back_for_plain_text(self):
        assert preview("info", "hello") == "info hello"

    def test_preview_summarizes_each_variant(self):
        assert preview("task_handoff", task_handoff("Write it", "ctx").encode()) == "handoff Write it"
        assert preview("task_handoff", task_handoff("Write it", "c", "high").encode()) == "handoff [high] Write it"
        assert preview("query", query("Why?").encode()) == "query Why?"
        assert preview("completed", completed("Done", ["a", "b"]).encode()) == "completed Done | 2 files"
        assert preview("completed", completed("Done").encode()) == "completed Done"

    def test_preview_truncates_long_text(self):
        summary = preview("query", query("x" * 200).encode())
        assert summary.endswith("…")
        assert len(summary) < 100


class TestPriority:
    @pytest.mark.parametrize("value,expected", [("high", "high"), ("HIGH", "high"), ("  low ", "low")])
    def test_coerce_normalizes(self, value, expected):
        assert TaskPriority.coerce(value).value == expected

    @pytest.mark.parametrize("value", [None, "nonsense", ""])
    def test_coerce_defaults_to_normal(self, value):
        assert TaskPriority.coerce(value) is TaskPriority.NORMAL

    def test_rank_orders_priorities(self):
        ranks = [TaskPriority.LOW.rank, TaskPriority.NORMAL.rank, TaskPriority.HIGH.rank, TaskPriority.CRITICAL.rank]
        assert ranks == sorted(ranks)


class TestBus:
    @pytest.fixture
    def bus(self, tmp_path):
        instance = Bus(tmp_path / "ecc2.db")
        instance.ensure_schema()
        return instance

    def test_schema_matches_the_ecc2_columns(self, bus):
        with sqlite3.connect(bus.db_path) as connection:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(messages)")]
        assert columns == ["id", "from_session", "to_session", "content", "msg_type", "read", "timestamp"]

    def test_ensure_schema_is_idempotent(self, bus):
        bus.ensure_schema()
        bus.send("a", "b", query("q"))
        bus.ensure_schema()
        assert len(bus.feed()) == 1

    def test_send_and_read_back(self, bus):
        bus.send("company:chief", "company:qa-editor", task_handoff("Review it", "ctx"))
        messages = bus.inbox("company:qa-editor")
        assert len(messages) == 1
        assert messages[0].from_session == "company:chief"
        assert messages[0].msg_type == "task_handoff"
        assert messages[0].envelope.payload["task"] == "Review it"
        assert messages[0].read is False

    def test_stored_content_is_the_wire_format(self, bus):
        bus.send("a", "b", query("Why?"))
        with sqlite3.connect(bus.db_path) as connection:
            stored = connection.execute("SELECT content FROM messages").fetchone()[0]
        assert stored == '{"Query":{"question":"Why?"}}'

    def test_timestamp_is_rfc3339_utc(self, bus):
        bus.send("a", "b", query("q"))
        timestamp = bus.feed()[0].timestamp
        assert timestamp.endswith("+00:00")
        assert "T" in timestamp

    def test_send_many_is_atomic_and_ordered(self, bus):
        ids = bus.send_many([("a", "b", query(f"q{index}")) for index in range(3)])
        assert len(ids) == 3
        assert len(bus.feed()) == 3

    def test_feed_is_newest_first(self, bus):
        bus.send("a", "b", query("first"))
        bus.send("a", "b", query("second"))
        assert bus.feed()[0].envelope.payload["question"] == "second"

    def test_feed_filters_by_type(self, bus):
        bus.send("a", "b", query("q"))
        bus.send("a", "b", task_handoff("t"))
        assert len(bus.feed(msg_type="query")) == 1

    def test_feed_respects_limit(self, bus):
        bus.send_many([("a", "b", query(str(index))) for index in range(5)])
        assert len(bus.feed(limit=2)) == 2

    def test_outbox(self, bus):
        bus.send("a", "b", query("q"))
        bus.send("c", "b", query("q"))
        assert len(bus.outbox("a")) == 1

    def test_mark_read_and_unread_counts(self, bus):
        bus.send("a", "b", query("one"))
        bus.send("a", "b", query("two"))
        assert bus.unread_counts() == {"b": 2}

        unread = bus.inbox("b", unread_only=True)
        assert bus.mark_read([message.id for message in unread]) == 2
        assert bus.unread_counts() == {}
        assert bus.inbox("b", unread_only=True) == []

    def test_mark_read_with_no_ids_is_a_noop(self, bus):
        assert bus.mark_read([]) == 0

    def test_to_dict_shape(self, bus):
        bus.send("company:chief", "company:worker", task_handoff("Do it"))
        payload = bus.feed()[0].to_dict()
        assert payload["from"] == "company:chief"
        assert payload["msgType"] == "task_handoff"
        assert payload["summary"] == "handoff Do it"
        assert json.dumps(payload)
