"""mirrors.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsBackendsAdapter:
    """Structured adapter record for the mirrors backends subsystem."""

    key: str = "mirrors.backends.adapter"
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


def build_mirrors_backends_adapter(**overrides: object) -> MirrorsBackendsAdapter:
    """Build a MirrorsBackendsAdapter instance with optional metadata overrides."""
    return MirrorsBackendsAdapter(metadata=dict(overrides))
