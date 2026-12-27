"""Data models for Vercel bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VercelEventEnvelope:
    """Normalized event envelope emitted by `vercel`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class VercelSyncResult:
    """Summary returned after a Vercel sync operation."""

    bundle: str = "vercel"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
