"""Data models for GitButler bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitbutlerEventEnvelope:
    """Normalized event envelope emitted by `gitbutler`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class GitbutlerSyncResult:
    """Summary returned after a GitButler sync operation."""

    bundle: str = "gitbutler"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
