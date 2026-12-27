"""Data models for Radicle bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RadicleEventEnvelope:
    """Normalized event envelope emitted by `radicle`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class RadicleSyncResult:
    """Summary returned after a Radicle sync operation."""

    bundle: str = "radicle"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
