"""trails.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsHandlersQueries:
    """Structured queries record for the trails handlers subsystem."""

    key: str = "trails.handlers.queries"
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


def build_trails_handlers_queries(**overrides: object) -> TrailsHandlersQueries:
    """Build a TrailsHandlersQueries instance with optional metadata overrides."""
    return TrailsHandlersQueries(metadata=dict(overrides))
