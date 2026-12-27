"""Data structures for AnvilGit `processing`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ProcessingContext:
    """Execution context carried through `processing` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class ProcessingRecord:
    """Normalized record emitted by `processing`."""

    record_id: str
    domain: str = "processing"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
