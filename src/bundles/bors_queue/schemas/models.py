"""Data models for bors-ng Queue bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BorsQueueEventEnvelope:
    """Normalized event envelope emitted by `bors_queue`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class BorsQueueSyncResult:
    """Summary returned after a bors-ng Queue sync operation."""

    bundle: str = "bors_queue"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
