"""Domain value types for the AnvilGit notifications service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class NotificationsState(str, Enum):
    """Canonical lifecycle states for notifications operations."""

    QUEUED = "queued"
    ROUTING = "routing"
    DELIVERED = "delivered"
    MUTED = "muted"


SERVICE_CAPABILITIES: tuple[str, ...] = ("digest_batch", "mention_route", "escalation")
SERVICE_METRICS: tuple[str, ...] = ("sent_ok", "suppressed", "bounced")


@dataclass(slots=True)
class NotificationsSnapshot:
    """Point-in-time operational snapshot for notifications."""

    service: str = "notifications"
    layer: str = "integration"
    state: NotificationsState = NotificationsState.QUEUED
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
