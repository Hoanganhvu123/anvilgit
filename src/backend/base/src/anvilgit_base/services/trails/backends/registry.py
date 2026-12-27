"""trails.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsBackendsRegistry:
    """Structured registry record for the trails backends subsystem."""

    key: str = "trails.backends.registry"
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


def build_trails_backends_registry(**overrides: object) -> TrailsBackendsRegistry:
    """Build a TrailsBackendsRegistry instance with optional metadata overrides."""
    return TrailsBackendsRegistry(metadata=dict(overrides))
