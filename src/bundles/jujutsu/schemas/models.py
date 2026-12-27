"""Data models for Jujutsu (jj) bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JujutsuEventEnvelope:
    """Normalized event envelope emitted by `jujutsu`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class JujutsuSyncResult:
    """Summary returned after a Jujutsu (jj) sync operation."""

    bundle: str = "jujutsu"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
