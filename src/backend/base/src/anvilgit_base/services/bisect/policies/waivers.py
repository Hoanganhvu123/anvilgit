"""bisect.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectPoliciesWaivers:
    """Structured waivers record for the bisect policies subsystem."""

    key: str = "bisect.policies.waivers"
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


def build_bisect_policies_waivers(**overrides: object) -> BisectPoliciesWaivers:
    """Build a BisectPoliciesWaivers instance with optional metadata overrides."""
    return BisectPoliciesWaivers(metadata=dict(overrides))
