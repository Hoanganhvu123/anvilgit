"""Data models for Forgejo bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ForgejoEventEnvelope:
    """Normalized event envelope emitted by `forgejo`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class ForgejoSyncResult:
    """Summary returned after a Forgejo sync operation."""

    bundle: str = "forgejo"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
