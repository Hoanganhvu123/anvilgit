"""Data models for Cursor Origin bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CursorOriginEventEnvelope:
    """Normalized event envelope emitted by `cursor_origin`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class CursorOriginSyncResult:
    """Summary returned after a Cursor Origin sync operation."""

    bundle: str = "cursor_origin"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
