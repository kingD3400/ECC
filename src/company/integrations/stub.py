"""In-memory adapters satisfying the four integration contracts.

These are the defaults. They keep the company runnable and fully testable with
no credentials, no network, and no vendor accounts — which is what lets the
whole test suite run in CI.

The contracts in ``base`` are ``Protocol`` classes, so these stubs satisfy them
structurally without inheriting. State lives in instance dictionaries, so each
adapter is isolated per instance.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from typing import Any

from company.integrations.base import Contact, Document, IntegrationError, Post, Ticket


class _Counter:
    """Monotonic id source, so stub ids are stable and readable."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._counter = itertools.count(1)

    def next(self) -> str:
        return f"{self._prefix}-{next(self._counter)}"


class StubCRM:
    """In-memory CRM."""

    contract = "crm"

    def __init__(self, name: str = "stub-crm") -> None:
        self.name = name
        self._contacts: dict[str, Contact] = {}
        self._ids = _Counter("contact")

    def healthy(self) -> bool:
        return True

    def upsert_contact(self, contact: Contact) -> Contact:
        contact_id = contact.id or self._ids.next()
        stored = Contact(
            id=contact_id,
            name=contact.name,
            email=contact.email,
            company=contact.company,
            score=contact.score,
            tags=tuple(contact.tags),
            fields=dict(contact.fields),
        )
        self._contacts[contact_id] = stored
        return stored

    def find_contacts(self, query: str = "", *, limit: int = 25) -> list[Contact]:
        needle = query.strip().lower()
        matches = [
            contact
            for contact in self._contacts.values()
            if not needle
            or needle in contact.name.lower()
            or needle in (contact.company or "").lower()
            or needle in (contact.email or "").lower()
        ]
        matches.sort(key=lambda contact: (-contact.score, contact.name))
        return matches[: max(0, limit)]

    def tag_contact(self, contact_id: str, tags: Sequence[str]) -> Contact:
        contact = self._contacts.get(contact_id)
        if contact is None:
            raise IntegrationError(f"Unknown contact: {contact_id!r}")
        merged = tuple(dict.fromkeys([*contact.tags, *tags]))
        updated = Contact(
            id=contact.id,
            name=contact.name,
            email=contact.email,
            company=contact.company,
            score=contact.score,
            tags=merged,
            fields=dict(contact.fields),
        )
        self._contacts[contact_id] = updated
        return updated


class StubCMS:
    """In-memory CMS."""

    contract = "cms"

    def __init__(self, name: str = "stub-cms") -> None:
        self.name = name
        self._documents: dict[str, Document] = {}
        self._ids = _Counter("doc")

    def healthy(self) -> bool:
        return True

    def create_document(self, document: Document) -> Document:
        document_id = document.id or self._ids.next()
        stored = Document(
            id=document_id,
            title=document.title,
            body=document.body,
            status=document.status,
            fields=dict(document.fields),
        )
        self._documents[document_id] = stored
        return stored

    def update_document(self, document_id: str, **changes: Any) -> Document:
        document = self._documents.get(document_id)
        if document is None:
            raise IntegrationError(f"Unknown document: {document_id!r}")
        updated = Document(
            id=document.id,
            title=str(changes.get("title", document.title)),
            body=str(changes.get("body", document.body)),
            status=str(changes.get("status", document.status)),
            fields={**document.fields, **changes.get("fields", {})},
        )
        self._documents[document_id] = updated
        return updated

    def get_document(self, document_id: str) -> Document | None:
        return self._documents.get(document_id)

    def list_documents(self, *, status: str | None = None) -> list[Document]:
        documents = list(self._documents.values())
        if status is not None:
            documents = [document for document in documents if document.status == status]
        return documents


class StubPM:
    """In-memory project management system."""

    contract = "pm"

    def __init__(self, name: str = "stub-pm") -> None:
        self.name = name
        self._tickets: dict[str, Ticket] = {}
        self._ids = _Counter("ticket")

    def healthy(self) -> bool:
        return True

    def create_ticket(self, ticket: Ticket) -> Ticket:
        ticket_id = ticket.id or self._ids.next()
        stored = Ticket(
            id=ticket_id,
            title=ticket.title,
            status=ticket.status,
            assignee=ticket.assignee,
            fields=dict(ticket.fields),
        )
        self._tickets[ticket_id] = stored
        return stored

    def update_ticket(self, ticket_id: str, **changes: Any) -> Ticket:
        ticket = self._tickets.get(ticket_id)
        if ticket is None:
            raise IntegrationError(f"Unknown ticket: {ticket_id!r}")
        updated = Ticket(
            id=ticket.id,
            title=str(changes.get("title", ticket.title)),
            status=str(changes.get("status", ticket.status)),
            assignee=changes.get("assignee", ticket.assignee),
            fields={**ticket.fields, **changes.get("fields", {})},
        )
        self._tickets[ticket_id] = updated
        return updated

    def list_tickets(self, *, status: str | None = None, assignee: str | None = None) -> list[Ticket]:
        tickets = list(self._tickets.values())
        if status is not None:
            tickets = [ticket for ticket in tickets if ticket.status == status]
        if assignee is not None:
            tickets = [ticket for ticket in tickets if ticket.assignee == assignee]
        return tickets


class StubComms:
    """In-memory communication platform."""

    contract = "comms"

    def __init__(self, name: str = "stub-comms") -> None:
        self.name = name
        self._channels: dict[str, list[Post]] = {}
        self._ids = _Counter("post")

    def healthy(self) -> bool:
        return True

    def post(self, channel: str, text: str) -> Post:
        message = Post(id=self._ids.next(), channel=channel, text=text)
        self._channels.setdefault(channel, []).append(message)
        return message

    def history(self, channel: str, *, limit: int = 25) -> list[Post]:
        return list(reversed(self._channels.get(channel, [])))[: max(0, limit)]
