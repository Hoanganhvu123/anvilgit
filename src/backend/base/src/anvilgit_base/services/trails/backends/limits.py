"""trails.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsBackendsLimits:
    """Structured limits record for the trails backends subsystem."""

    key: str = "trails.backends.limits"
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


def build_trails_backends_limits(**overrides: object) -> TrailsBackendsLimits:
    """Build a TrailsBackendsLimits instance with optional metadata overrides."""
    return TrailsBackendsLimits(metadata=dict(overrides))
