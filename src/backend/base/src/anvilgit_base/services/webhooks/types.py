"""Domain value types for the AnvilGit webhooks service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class WebhooksState(str, Enum):
    """Canonical lifecycle states for webhooks operations."""

    PENDING = "pending"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    RETRYING = "retrying"
    DEAD_LETTER = "dead_letter"


SERVICE_CAPABILITIES: tuple[str, ...] = ("hmac_sha256", "ssrf_guard", "backoff_jitter")
SERVICE_METRICS: tuple[str, ...] = ("deliveries_ok", "ssrf_blocks", "retries")


@dataclass(slots=True)
class WebhooksSnapshot:
    """Point-in-time operational snapshot for webhooks."""

    service: str = "webhooks"
    layer: str = "integration"
    state: WebhooksState = WebhooksState.PENDING
    active_items: int = 0
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "layer": self.layer,
            "state": self.state.value,
            "active_items": self.active_items,
            "counters": dict(self.counters),
        }
