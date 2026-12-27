"""Data structures for AnvilGit `io`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class IoContext:
    """Execution context carried through `io` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class IoRecord:
    """Normalized record emitted by `io`."""

    record_id: str
    domain: str = "io"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
