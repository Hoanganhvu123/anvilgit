"""billing_quota.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaBackendsHealth:
    """Structured health record for the billing_quota backends subsystem."""

    key: str = "billing_quota.backends.health"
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


def build_billing_quota_backends_health(**overrides: object) -> BillingQuotaBackendsHealth:
    """Build a BillingQuotaBackendsHealth instance with optional metadata overrides."""
    return BillingQuotaBackendsHealth(metadata=dict(overrides))
