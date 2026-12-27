"""mirrors.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsBackendsRegistry:
    """Structured registry record for the mirrors backends subsystem."""

    key: str = "mirrors.backends.registry"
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


def build_mirrors_backends_registry(**overrides: object) -> MirrorsBackendsRegistry:
    """Build a MirrorsBackendsRegistry instance with optional metadata overrides."""
    return MirrorsBackendsRegistry(metadata=dict(overrides))
