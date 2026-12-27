"""billing_quota.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaHandlersEvents:
    """Structured events record for the billing_quota handlers subsystem."""

    key: str = "billing_quota.handlers.events"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("runner_mins", "storage_cap", "seat_limit")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_billing_quota_handlers_events(**overrides: object) -> BillingQuotaHandlersEvents:
    """Build a BillingQuotaHandlersEvents instance with optional metadata overrides."""
    return BillingQuotaHandlersEvents(metadata=dict(overrides))
