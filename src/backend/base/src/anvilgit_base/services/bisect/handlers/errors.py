"""bisect.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectHandlersErrors:
    """Structured errors record for the bisect handlers subsystem."""

    key: str = "bisect.handlers.errors"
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


def build_bisect_handlers_errors(**overrides: object) -> BisectHandlersErrors:
    """Build a BisectHandlersErrors instance with optional metadata overrides."""
    return BisectHandlersErrors(metadata=dict(overrides))
