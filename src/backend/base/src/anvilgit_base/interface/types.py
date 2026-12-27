"""Data structures for AnvilGit `interface`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class InterfaceContext:
    """Execution context carried through `interface` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class InterfaceRecord:
    """Normalized record emitted by `interface`."""

    record_id: str
    domain: str = "interface"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
