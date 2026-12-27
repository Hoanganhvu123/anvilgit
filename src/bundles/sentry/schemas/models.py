"""Data models for Sentry bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SentryEventEnvelope:
    """Normalized event envelope emitted by `sentry`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class SentrySyncResult:
    """Summary returned after a Sentry sync operation."""

    bundle: str = "sentry"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
