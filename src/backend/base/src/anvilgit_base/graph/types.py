"""Data structures for AnvilGit `graph`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class GraphContext:
    """Execution context carried through `graph` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class GraphRecord:
    """Normalized record emitted by `graph`."""

    record_id: str
    domain: str = "graph"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
