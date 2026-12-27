"""mirrors.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsHandlersDispatch:
    """Structured dispatch record for the mirrors handlers subsystem."""

    key: str = "mirrors.handlers.dispatch"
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


def build_mirrors_handlers_dispatch(**overrides: object) -> MirrorsHandlersDispatch:
    """Build a MirrorsHandlersDispatch instance with optional metadata overrides."""
    return MirrorsHandlersDispatch(metadata=dict(overrides))
