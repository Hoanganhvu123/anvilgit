"""Data models for Slack bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SlackEventEnvelope:
    """Normalized event envelope emitted by `slack`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class SlackSyncResult:
    """Summary returned after a Slack sync operation."""

    bundle: str = "slack"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
