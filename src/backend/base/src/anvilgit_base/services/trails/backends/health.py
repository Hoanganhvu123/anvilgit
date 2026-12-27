"""trails.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsBackendsHealth:
    """Structured health record for the trails backends subsystem."""

    key: str = "trails.backends.health"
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


def build_trails_backends_health(**overrides: object) -> TrailsBackendsHealth:
    """Build a TrailsBackendsHealth instance with optional metadata overrides."""
    return TrailsBackendsHealth(metadata=dict(overrides))
