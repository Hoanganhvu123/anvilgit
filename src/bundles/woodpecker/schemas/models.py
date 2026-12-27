"""Data models for Woodpecker CI bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WoodpeckerEventEnvelope:
    """Normalized event envelope emitted by `woodpecker`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class WoodpeckerSyncResult:
    """Summary returned after a Woodpecker CI sync operation."""

    bundle: str = "woodpecker"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
