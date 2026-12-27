"""Data structures for AnvilGit `commit_memory`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class CommitMemoryContext:
    """Execution context carried through `commit_memory` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class CommitMemoryRecord:
    """Normalized record emitted by `commit_memory`."""

    record_id: str
    domain: str = "commit_memory"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
