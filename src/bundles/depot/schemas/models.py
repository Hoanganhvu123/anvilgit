"""Data models for Depot bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DepotEventEnvelope:
    """Normalized event envelope emitted by `depot`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class DepotSyncResult:
    """Summary returned after a Depot sync operation."""

    bundle: str = "depot"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
