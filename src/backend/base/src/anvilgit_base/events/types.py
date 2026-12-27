"""Data structures for AnvilGit `events`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class EventsContext:
    """Execution context carried through `events` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class EventsRecord:
    """Normalized record emitted by `events`."""

    record_id: str
    domain: str = "events"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
