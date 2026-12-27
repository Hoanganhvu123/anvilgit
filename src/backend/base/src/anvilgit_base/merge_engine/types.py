"""Data structures for AnvilGit `merge_engine`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class MergeEngineContext:
    """Execution context carried through `merge_engine` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class MergeEngineRecord:
    """Normalized record emitted by `merge_engine`."""

    record_id: str
    domain: str = "merge_engine"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
