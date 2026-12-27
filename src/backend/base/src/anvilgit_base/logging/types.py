"""Data structures for AnvilGit `logging`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class LoggingContext:
    """Execution context carried through `logging` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class LoggingRecord:
    """Normalized record emitted by `logging`."""

    record_id: str
    domain: str = "logging"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
