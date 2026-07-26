"""External-system integration contracts, stubs, and registry."""

from company.integrations.base import (
    CONTRACTS,
    CMSAdapter,
    CommsAdapter,
    Contact,
    CRMAdapter,
    Document,
    Integration,
    IntegrationError,
    PMAdapter,
    Post,
    Ticket,
)
from company.integrations.registry import (
    MCP_BINDINGS,
    McpBinding,
    Registry,
    bindings_for,
    default_adapters,
)
from company.integrations.stub import StubCMS, StubComms, StubCRM, StubPM

__all__ = (
    "CONTRACTS",
    "CMSAdapter",
    "CRMAdapter",
    "CommsAdapter",
    "Contact",
    "Document",
    "Integration",
    "IntegrationError",
    "MCP_BINDINGS",
    "McpBinding",
    "PMAdapter",
    "Post",
    "Registry",
    "StubCMS",
    "StubCRM",
    "StubComms",
    "StubPM",
    "Ticket",
    "bindings_for",
    "default_adapters",
)
