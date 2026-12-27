"""billing_quota.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaPoliciesWaivers:
    """Structured waivers record for the billing_quota policies subsystem."""

    key: str = "billing_quota.policies.waivers"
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


def build_billing_quota_policies_waivers(**overrides: object) -> BillingQuotaPoliciesWaivers:
    """Build a BillingQuotaPoliciesWaivers instance with optional metadata overrides."""
    return BillingQuotaPoliciesWaivers(metadata=dict(overrides))
