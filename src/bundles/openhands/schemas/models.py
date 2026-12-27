"""Data models for OpenHands bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class OpenhandsEventEnvelope:
    """Normalized event envelope emitted by `openhands`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class OpenhandsSyncResult:
    """Summary returned after a OpenHands sync operation."""

    bundle: str = "openhands"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
