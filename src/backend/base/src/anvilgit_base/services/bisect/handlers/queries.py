"""bisect.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectHandlersQueries:
    """Structured queries record for the bisect handlers subsystem."""

    key: str = "bisect.handlers.queries"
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


def build_bisect_handlers_queries(**overrides: object) -> BisectHandlersQueries:
    """Build a BisectHandlersQueries instance with optional metadata overrides."""
    return BisectHandlersQueries(metadata=dict(overrides))
