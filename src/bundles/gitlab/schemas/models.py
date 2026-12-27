"""Data models for GitLab bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitlabEventEnvelope:
    """Normalized event envelope emitted by `gitlab`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class GitlabSyncResult:
    """Summary returned after a GitLab sync operation."""

    bundle: str = "gitlab"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
