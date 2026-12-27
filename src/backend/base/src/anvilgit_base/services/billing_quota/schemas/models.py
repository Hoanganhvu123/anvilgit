"""billing_quota.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaSchemasModels:
    """Structured models record for the billing_quota schemas subsystem."""

    key: str = "billing_quota.schemas.models"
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


def build_billing_quota_schemas_models(**overrides: object) -> BillingQuotaSchemasModels:
    """Build a BillingQuotaSchemasModels instance with optional metadata overrides."""
    return BillingQuotaSchemasModels(metadata=dict(overrides))
