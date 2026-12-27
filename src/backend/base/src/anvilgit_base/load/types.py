"""Data structures for AnvilGit `load`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class LoadContext:
    """Execution context carried through `load` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class LoadRecord:
    """Normalized record emitted by `load`."""

    record_id: str
    domain: str = "load"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
