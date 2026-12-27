"""Data models for Bitbucket bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BitbucketEventEnvelope:
    """Normalized event envelope emitted by `bitbucket`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class BitbucketSyncResult:
    """Summary returned after a Bitbucket sync operation."""

    bundle: str = "bitbucket"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
