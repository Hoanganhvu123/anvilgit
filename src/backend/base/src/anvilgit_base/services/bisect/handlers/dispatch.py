"""bisect.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectHandlersDispatch:
    """Structured dispatch record for the bisect handlers subsystem."""

    key: str = "bisect.handlers.dispatch"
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


def build_bisect_handlers_dispatch(**overrides: object) -> BisectHandlersDispatch:
    """Build a BisectHandlersDispatch instance with optional metadata overrides."""
    return BisectHandlersDispatch(metadata=dict(overrides))
