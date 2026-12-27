"""billing_quota.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaPoliciesQuotas:
    """Structured quotas record for the billing_quota policies subsystem."""

    key: str = "billing_quota.policies.quotas"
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


def build_billing_quota_policies_quotas(**overrides: object) -> BillingQuotaPoliciesQuotas:
    """Build a BillingQuotaPoliciesQuotas instance with optional metadata overrides."""
    return BillingQuotaPoliciesQuotas(metadata=dict(overrides))
