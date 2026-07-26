"""Adapter resolution and the MCP binding descriptor.

Two jobs:

1. Hold a registry mapping contract name -> adapter instance, defaulting to the
   in-memory stubs so nothing needs credentials to run.
2. Describe which MCP servers *could* satisfy each contract. Descriptors only —
   this module makes no network calls and instantiates no MCP client. Wiring a
   descriptor to a live server is v2 work; naming them here is what makes that
   a small change rather than a redesign.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from company.integrations.base import CONTRACTS, IntegrationError
from company.integrations.stub import StubCMS, StubComms, StubCRM, StubPM


@dataclass(frozen=True)
class McpBinding:
    """A candidate MCP server for one contract."""

    contract: str
    server: str
    note: str


#: MCP servers commonly available in ECC environments, mapped to the contract
#: each could satisfy. Availability is environment-specific — presence here is
#: not a promise the server is connected.
MCP_BINDINGS: tuple[McpBinding, ...] = (
    McpBinding("pm", "github", "Issues and pull requests as work tracking"),
    McpBinding("pm", "Linear", "Native issue, project, and cycle tracking"),
    McpBinding("comms", "Slack", "Channel posts and threads"),
    McpBinding("comms", "Gmail", "Email drafts and threads"),
    McpBinding("cms", "Google_Drive", "Documents and shared assets"),
    McpBinding("cms", "Figma", "Design assets and design-system tokens"),
    McpBinding("crm", "Supabase", "Contact tables via SQL"),
)


def bindings_for(contract: str) -> list[McpBinding]:
    """MCP candidates for one contract."""
    return [binding for binding in MCP_BINDINGS if binding.contract == contract]


def default_adapters() -> dict[str, Any]:
    """A fresh set of stub adapters, one per contract."""
    return {"crm": StubCRM(), "cms": StubCMS(), "pm": StubPM(), "comms": StubComms()}


class Registry:
    """Contract name -> adapter, with stubs as the default."""

    def __init__(self, adapters: dict[str, Any] | None = None) -> None:
        self._adapters: dict[str, Any] = default_adapters()
        if adapters:
            for contract, adapter in adapters.items():
                self.register(contract, adapter)

    def register(self, contract: str, adapter: Any) -> None:
        """Bind an adapter to a contract, replacing any existing binding."""
        if contract not in CONTRACTS:
            raise IntegrationError(f"Unknown contract {contract!r}; expected one of {', '.join(CONTRACTS)}")
        declared = getattr(adapter, "contract", None)
        if declared is not None and declared != contract:
            raise IntegrationError(f"Adapter declares contract {declared!r} but was registered as {contract!r}")
        self._adapters[contract] = adapter

    def get(self, contract: str) -> Any:
        """The adapter bound to a contract."""
        try:
            return self._adapters[contract]
        except KeyError:
            raise IntegrationError(f"No adapter registered for contract {contract!r}") from None

    def describe(self) -> list[dict[str, Any]]:
        """Registry state plus MCP candidates, for ``--json`` output."""
        return [
            {
                "contract": contract,
                "adapter": getattr(self._adapters[contract], "name", type(self._adapters[contract]).__name__),
                "healthy": bool(self._adapters[contract].healthy()),
                "mcpCandidates": [
                    {"server": binding.server, "note": binding.note} for binding in bindings_for(contract)
                ],
            }
            for contract in CONTRACTS
        ]
