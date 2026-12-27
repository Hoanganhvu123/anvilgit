"""Data models for Snyk bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SnykEventEnvelope:
    """Normalized event envelope emitted by `snyk`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class SnykSyncResult:
    """Summary returned after a Snyk sync operation."""

    bundle: str = "snyk"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
