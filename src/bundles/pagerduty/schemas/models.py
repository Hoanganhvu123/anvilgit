"""Data models for PagerDuty bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PagerdutyEventEnvelope:
    """Normalized event envelope emitted by `pagerduty`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PagerdutySyncResult:
    """Summary returned after a PagerDuty sync operation."""

    bundle: str = "pagerduty"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
