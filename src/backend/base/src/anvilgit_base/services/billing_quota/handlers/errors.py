"""billing_quota.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaHandlersErrors:
    """Structured errors record for the billing_quota handlers subsystem."""

    key: str = "billing_quota.handlers.errors"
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


def build_billing_quota_handlers_errors(**overrides: object) -> BillingQuotaHandlersErrors:
    """Build a BillingQuotaHandlersErrors instance with optional metadata overrides."""
    return BillingQuotaHandlersErrors(metadata=dict(overrides))
