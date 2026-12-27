"""billing_quota.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaBackendsLimits:
    """Structured limits record for the billing_quota backends subsystem."""

    key: str = "billing_quota.backends.limits"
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


def build_billing_quota_backends_limits(**overrides: object) -> BillingQuotaBackendsLimits:
    """Build a BillingQuotaBackendsLimits instance with optional metadata overrides."""
    return BillingQuotaBackendsLimits(metadata=dict(overrides))
