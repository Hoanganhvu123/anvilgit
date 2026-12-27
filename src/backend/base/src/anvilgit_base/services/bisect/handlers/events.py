"""bisect.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectHandlersEvents:
    """Structured events record for the bisect handlers subsystem."""

    key: str = "bisect.handlers.events"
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


def build_bisect_handlers_events(**overrides: object) -> BisectHandlersEvents:
    """Build a BisectHandlersEvents instance with optional metadata overrides."""
    return BisectHandlersEvents(metadata=dict(overrides))
