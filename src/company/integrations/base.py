"""Integration contracts for external systems.

Four capability contracts cover what the company needs from the outside world.
Roles declare which ones they use via ``integrations:`` in the roster.

These are ``Protocol`` classes on purpose: an adapter satisfies a contract by
shape, so a stub, an MCP-backed binding, and a future vendor client are all
interchangeable without inheriting from anything here.

v1 ships the contracts plus in-memory stubs. No adapter in this package makes a
network call.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

#: The four contract names, matching the ``integration`` enum in
#: ``schemas/agent-company.schema.json``.
CONTRACTS = ("crm", "cms", "pm", "comms")


class IntegrationError(RuntimeError):
    """Raised when an adapter cannot satisfy a request."""


@dataclass
class Contact:
    """A person or company record in a CRM."""

    id: str
    name: str
    email: str | None = None
    company: str | None = None
    score: float = 0.0
    tags: tuple[str, ...] = ()
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class Document:
    """A content item in a CMS."""

    id: str
    title: str
    body: str
    status: str = "draft"
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class Ticket:
    """A task in a project management system."""

    id: str
    title: str
    status: str = "open"
    assignee: str | None = None
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class Post:
    """A message posted to a communication platform."""

    id: str
    channel: str
    text: str
    fields: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class Integration(Protocol):
    """Common surface every adapter exposes."""

    name: str
    contract: str

    def healthy(self) -> bool:
        """Whether the adapter is usable right now."""
        ...


@runtime_checkable
class CRMAdapter(Integration, Protocol):
    """Lead and contact storage."""

    def upsert_contact(self, contact: Contact) -> Contact: ...

    def find_contacts(self, query: str = "", *, limit: int = 25) -> list[Contact]: ...

    def tag_contact(self, contact_id: str, tags: Sequence[str]) -> Contact: ...


@runtime_checkable
class CMSAdapter(Integration, Protocol):
    """Content storage and publication."""

    def create_document(self, document: Document) -> Document: ...

    def update_document(self, document_id: str, **changes: Any) -> Document: ...

    def get_document(self, document_id: str) -> Document | None: ...

    def list_documents(self, *, status: str | None = None) -> list[Document]: ...


@runtime_checkable
class PMAdapter(Integration, Protocol):
    """Project and issue tracking."""

    def create_ticket(self, ticket: Ticket) -> Ticket: ...

    def update_ticket(self, ticket_id: str, **changes: Any) -> Ticket: ...

    def list_tickets(self, *, status: str | None = None, assignee: str | None = None) -> list[Ticket]: ...


@runtime_checkable
class CommsAdapter(Integration, Protocol):
    """Outbound messaging to humans."""

    def post(self, channel: str, text: str) -> Post: ...

    def history(self, channel: str, *, limit: int = 25) -> list[Post]: ...
