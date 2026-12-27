"""bisect.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectPoliciesQuotas:
    """Structured quotas record for the bisect policies subsystem."""

    key: str = "bisect.policies.quotas"
    layer: str = "merge"
    active: bool = True
    tags: tuple[str, ...] = ("binary_split", "midpoint_pick", "culprit_eject")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_bisect_policies_quotas(**overrides: object) -> BisectPoliciesQuotas:
    """Build a BisectPoliciesQuotas instance with optional metadata overrides."""
    return BisectPoliciesQuotas(metadata=dict(overrides))
