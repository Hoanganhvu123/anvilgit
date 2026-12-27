"""billing_quota.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaBackendsAdapter:
    """Structured adapter record for the billing_quota backends subsystem."""

    key: str = "billing_quota.backends.adapter"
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


def build_billing_quota_backends_adapter(**overrides: object) -> BillingQuotaBackendsAdapter:
    """Build a BillingQuotaBackendsAdapter instance with optional metadata overrides."""
    return BillingQuotaBackendsAdapter(metadata=dict(overrides))
