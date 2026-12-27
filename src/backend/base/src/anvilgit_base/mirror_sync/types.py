"""Data structures for AnvilGit `mirror_sync`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class MirrorSyncContext:
    """Execution context carried through `mirror_sync` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class MirrorSyncRecord:
    """Normalized record emitted by `mirror_sync`."""

    record_id: str
    domain: str = "mirror_sync"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
