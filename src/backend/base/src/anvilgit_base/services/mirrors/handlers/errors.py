"""mirrors.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsHandlersErrors:
    """Structured errors record for the mirrors handlers subsystem."""

    key: str = "mirrors.handlers.errors"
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


def build_mirrors_handlers_errors(**overrides: object) -> MirrorsHandlersErrors:
    """Build a MirrorsHandlersErrors instance with optional metadata overrides."""
    return MirrorsHandlersErrors(metadata=dict(overrides))
