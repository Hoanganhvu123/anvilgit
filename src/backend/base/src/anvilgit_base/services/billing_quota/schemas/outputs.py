"""billing_quota.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaSchemasOutputs:
    """Structured outputs record for the billing_quota schemas subsystem."""

    key: str = "billing_quota.schemas.outputs"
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


def build_billing_quota_schemas_outputs(**overrides: object) -> BillingQuotaSchemasOutputs:
    """Build a BillingQuotaSchemasOutputs instance with optional metadata overrides."""
    return BillingQuotaSchemasOutputs(metadata=dict(overrides))
