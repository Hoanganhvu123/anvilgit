"""Data structures for AnvilGit `agent_trails`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class AgentTrailsContext:
    """Execution context carried through `agent_trails` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class AgentTrailsRecord:
    """Normalized record emitted by `agent_trails`."""

    record_id: str
    domain: str = "agent_trails"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
