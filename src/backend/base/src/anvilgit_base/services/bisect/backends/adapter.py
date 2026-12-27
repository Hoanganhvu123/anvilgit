"""bisect.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectBackendsAdapter:
    """Structured adapter record for the bisect backends subsystem."""

    key: str = "bisect.backends.adapter"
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


def build_bisect_backends_adapter(**overrides: object) -> BisectBackendsAdapter:
    """Build a BisectBackendsAdapter instance with optional metadata overrides."""
    return BisectBackendsAdapter(metadata=dict(overrides))
