"""Data models for Gitea bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GiteaEventEnvelope:
    """Normalized event envelope emitted by `gitea`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class GiteaSyncResult:
    """Summary returned after a Gitea sync operation."""

    bundle: str = "gitea"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
