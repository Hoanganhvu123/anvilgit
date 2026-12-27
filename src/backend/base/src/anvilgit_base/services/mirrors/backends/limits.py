"""mirrors.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsBackendsLimits:
    """Structured limits record for the mirrors backends subsystem."""

    key: str = "mirrors.backends.limits"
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


def build_mirrors_backends_limits(**overrides: object) -> MirrorsBackendsLimits:
    """Build a MirrorsBackendsLimits instance with optional metadata overrides."""
    return MirrorsBackendsLimits(metadata=dict(overrides))
