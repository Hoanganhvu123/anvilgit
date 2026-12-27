"""Data structures for AnvilGit `mcp_protocol`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class McpProtocolContext:
    """Execution context carried through `mcp_protocol` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class McpProtocolRecord:
    """Normalized record emitted by `mcp_protocol`."""

    record_id: str
    domain: str = "mcp_protocol"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
