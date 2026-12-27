"""billing_quota.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BillingQuotaSchemasInputs:
    """Structured inputs record for the billing_quota schemas subsystem."""

    key: str = "billing_quota.schemas.inputs"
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


def build_billing_quota_schemas_inputs(**overrides: object) -> BillingQuotaSchemasInputs:
    """Build a BillingQuotaSchemasInputs instance with optional metadata overrides."""
    return BillingQuotaSchemasInputs(metadata=dict(overrides))
