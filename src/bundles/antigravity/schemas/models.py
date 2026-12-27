"""Data models for Antigravity bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AntigravityEventEnvelope:
    """Normalized event envelope emitted by `antigravity`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class AntigravitySyncResult:
    """Summary returned after a Antigravity sync operation."""

    bundle: str = "antigravity"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
