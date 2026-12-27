"""Data structures for AnvilGit `exceptions`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ExceptionsContext:
    """Execution context carried through `exceptions` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class ExceptionsRecord:
    """Normalized record emitted by `exceptions`."""

    record_id: str
    domain: str = "exceptions"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
