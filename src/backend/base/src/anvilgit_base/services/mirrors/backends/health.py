"""mirrors.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsBackendsHealth:
    """Structured health record for the mirrors backends subsystem."""

    key: str = "mirrors.backends.health"
    layer: str = "sync"
    active: bool = True
    tags: tuple[str, ...] = ("pull_mirror", "push_mirror", "ref_filter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_mirrors_backends_health(**overrides: object) -> MirrorsBackendsHealth:
    """Build a MirrorsBackendsHealth instance with optional metadata overrides."""
    return MirrorsBackendsHealth(metadata=dict(overrides))
