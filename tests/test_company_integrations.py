"""Integration contracts, stub adapters, and the registry.

v1 ships contracts plus in-memory stubs. The point of these tests is that the
whole company runs with no credentials and no network.
"""

import pytest

from company.integrations import (
    CONTRACTS,
    CMSAdapter,
    CommsAdapter,
    Contact,
    CRMAdapter,
    Document,
    Integration,
    IntegrationError,
    PMAdapter,
    Registry,
    StubCMS,
    StubComms,
    StubCRM,
    StubPM,
    Ticket,
    bindings_for,
    default_adapters,
)
from company.roster import load_roster


class TestContracts:
    def test_stubs_satisfy_their_protocols_structurally(self):
        # The stubs do not inherit from the Protocols; satisfying them by shape
        # is what lets a future vendor client drop in unchanged.
        assert isinstance(StubCRM(), CRMAdapter)
        assert isinstance(StubCMS(), CMSAdapter)
        assert isinstance(StubPM(), PMAdapter)
        assert isinstance(StubComms(), CommsAdapter)

    def test_stubs_satisfy_the_common_integration_surface(self):
        for adapter in default_adapters().values():
            assert isinstance(adapter, Integration)
            assert adapter.healthy() is True

    def test_every_contract_has_a_default_adapter(self):
        adapters = default_adapters()
        assert set(adapters) == set(CONTRACTS)
        for contract, adapter in adapters.items():
            assert adapter.contract == contract

    def test_roster_integrations_are_all_known_contracts(self):
        for role in load_roster():
            for integration in role.integrations:
                assert integration in CONTRACTS, f"{role.id} declares unknown integration {integration}"


class TestStubCRM:
    def test_upsert_assigns_an_id_when_absent(self):
        crm = StubCRM()
        stored = crm.upsert_contact(Contact(id="", name="Ada"))
        assert stored.id
        assert stored.name == "Ada"

    def test_upsert_replaces_by_id(self):
        crm = StubCRM()
        crm.upsert_contact(Contact(id="c1", name="Ada"))
        crm.upsert_contact(Contact(id="c1", name="Ada L"))
        assert len(crm.find_contacts()) == 1
        assert crm.find_contacts()[0].name == "Ada L"

    def test_find_matches_name_company_and_email(self):
        crm = StubCRM()
        crm.upsert_contact(Contact(id="c1", name="Ada", company="Analytical", email="ada@example.com"))
        assert crm.find_contacts("ada")
        assert crm.find_contacts("analytical")
        assert crm.find_contacts("example.com")
        assert crm.find_contacts("nothing") == []

    def test_find_orders_by_score_descending(self):
        crm = StubCRM()
        crm.upsert_contact(Contact(id="low", name="Low", score=0.1))
        crm.upsert_contact(Contact(id="high", name="High", score=0.9))
        assert [contact.id for contact in crm.find_contacts()] == ["high", "low"]

    def test_find_respects_limit(self):
        crm = StubCRM()
        for index in range(5):
            crm.upsert_contact(Contact(id=f"c{index}", name=f"Name {index}"))
        assert len(crm.find_contacts(limit=2)) == 2

    def test_tagging_is_additive_and_deduplicated(self):
        crm = StubCRM()
        crm.upsert_contact(Contact(id="c1", name="Ada", tags=("warm",)))
        tagged = crm.tag_contact("c1", ["warm", "priority"])
        assert tagged.tags == ("warm", "priority")

    def test_tagging_unknown_contact_raises(self):
        with pytest.raises(IntegrationError, match="Unknown contact"):
            StubCRM().tag_contact("nope", ["x"])

    def test_instances_do_not_share_state(self):
        first = StubCRM()
        first.upsert_contact(Contact(id="c1", name="Ada"))
        assert StubCRM().find_contacts() == []


class TestStubCMS:
    def test_create_and_get(self):
        cms = StubCMS()
        created = cms.create_document(Document(id="", title="Post", body="Body"))
        assert cms.get_document(created.id).title == "Post"

    def test_update_changes_only_named_fields(self):
        cms = StubCMS()
        created = cms.create_document(Document(id="d1", title="Post", body="Body"))
        updated = cms.update_document(created.id, status="published")
        assert updated.status == "published"
        assert updated.title == "Post"
        assert updated.body == "Body"

    def test_list_filters_by_status(self):
        cms = StubCMS()
        cms.create_document(Document(id="d1", title="A", body="", status="draft"))
        cms.create_document(Document(id="d2", title="B", body="", status="published"))
        assert [document.id for document in cms.list_documents(status="published")] == ["d2"]
        assert len(cms.list_documents()) == 2

    def test_get_unknown_returns_none(self):
        assert StubCMS().get_document("nope") is None

    def test_update_unknown_raises(self):
        with pytest.raises(IntegrationError, match="Unknown document"):
            StubCMS().update_document("nope", title="x")


class TestStubPM:
    def test_create_and_list(self):
        pm = StubPM()
        pm.create_ticket(Ticket(id="", title="Do it", assignee="chief"))
        assert len(pm.list_tickets()) == 1

    def test_filters_compose(self):
        pm = StubPM()
        pm.create_ticket(Ticket(id="t1", title="A", status="open", assignee="chief"))
        pm.create_ticket(Ticket(id="t2", title="B", status="done", assignee="chief"))
        pm.create_ticket(Ticket(id="t3", title="C", status="open", assignee="qa-editor"))
        assert [ticket.id for ticket in pm.list_tickets(status="open", assignee="chief")] == ["t1"]

    def test_update_unknown_raises(self):
        with pytest.raises(IntegrationError, match="Unknown ticket"):
            StubPM().update_ticket("nope", status="done")


class TestStubComms:
    def test_post_and_history(self):
        comms = StubComms()
        comms.post("general", "first")
        comms.post("general", "second")
        history = comms.history("general")
        assert [message.text for message in history] == ["second", "first"]

    def test_channels_are_isolated(self):
        comms = StubComms()
        comms.post("a", "one")
        assert comms.history("b") == []

    def test_history_respects_limit(self):
        comms = StubComms()
        for index in range(5):
            comms.post("general", str(index))
        assert len(comms.history("general", limit=2)) == 2


class TestRegistry:
    def test_defaults_to_stubs(self):
        registry = Registry()
        for contract in CONTRACTS:
            assert registry.get(contract).contract == contract

    def test_register_replaces_a_binding(self):
        registry = Registry()
        replacement = StubCRM(name="other-crm")
        registry.register("crm", replacement)
        assert registry.get("crm").name == "other-crm"

    def test_unknown_contract_rejected(self):
        with pytest.raises(IntegrationError, match="Unknown contract"):
            Registry().register("telepathy", StubCRM())

    def test_mismatched_adapter_rejected(self):
        # Registering a CRM under the CMS slot is a wiring bug worth catching.
        with pytest.raises(IntegrationError, match="declares contract"):
            Registry().register("cms", StubCRM())

    def test_describe_covers_every_contract(self):
        described = Registry().describe()
        assert [entry["contract"] for entry in described] == list(CONTRACTS)
        assert all(entry["healthy"] for entry in described)

    def test_describe_lists_mcp_candidates(self):
        described = {entry["contract"]: entry for entry in Registry().describe()}
        servers = [candidate["server"] for candidate in described["pm"]["mcpCandidates"]]
        assert "github" in servers

    def test_bindings_are_descriptors_only(self):
        # v1 names candidate servers; it does not construct clients for them.
        for contract in CONTRACTS:
            for binding in bindings_for(contract):
                assert binding.contract == contract
                assert binding.server and binding.note
