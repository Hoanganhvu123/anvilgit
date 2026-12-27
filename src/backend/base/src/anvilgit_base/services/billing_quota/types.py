"""Domain value types for the AnvilGit billing_quota service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class BillingQuotaState(str, Enum):
    """Canonical lifecycle states for billing_quota operations."""

    WITHIN_LIMIT = "within_limit"
    WARNING = "warning"
    THROTTLED = "throttled"
    BLOCKED = "blocked"


SERVICE_CAPABILITIES: tuple[str, ...] = ("runner_mins", "storage_cap", "seat_limit")
SERVICE_METRICS: tuple[str, ...] = ("quota_checks", "soft_alerts", "hard_blocks")


@dataclass(slots=True)
class BillingQuotaSnapshot:
    """Point-in-time operational snapshot for billing_quota."""

    service: str = "billing_quota"
    layer: str = "infra"
    state: BillingQuotaState = BillingQuotaState.WITHIN_LIMIT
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
