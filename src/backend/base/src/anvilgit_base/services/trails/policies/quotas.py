"""trails.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsPoliciesQuotas:
    """Structured quotas record for the trails policies subsystem."""

    key: str = "trails.policies.quotas"
    layer: str = "review"
    active: bool = True
    tags: tuple[str, ...] = ("ast_slop", "tamper_diff", "radius_budget")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_trails_policies_quotas(**overrides: object) -> TrailsPoliciesQuotas:
    """Build a TrailsPoliciesQuotas instance with optional metadata overrides."""
    return TrailsPoliciesQuotas(metadata=dict(overrides))
