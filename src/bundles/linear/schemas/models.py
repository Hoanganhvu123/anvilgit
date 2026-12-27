"""Data models for Linear bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LinearEventEnvelope:
    """Normalized event envelope emitted by `linear`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class LinearSyncResult:
    """Summary returned after a Linear sync operation."""

    bundle: str = "linear"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
