"""trails.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsPoliciesGuards:
    """Structured guards record for the trails policies subsystem."""

    key: str = "trails.policies.guards"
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


def build_trails_policies_guards(**overrides: object) -> TrailsPoliciesGuards:
    """Build a TrailsPoliciesGuards instance with optional metadata overrides."""
    return TrailsPoliciesGuards(metadata=dict(overrides))
