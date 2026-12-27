"""Data models for Turborepo bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TurborepoEventEnvelope:
    """Normalized event envelope emitted by `turborepo`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class TurborepoSyncResult:
    """Summary returned after a Turborepo sync operation."""

    bundle: str = "turborepo"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
