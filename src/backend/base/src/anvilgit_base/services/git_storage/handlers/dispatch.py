"""git_storage.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStorageHandlersDispatch:
    """Structured dispatch record for the git_storage handlers subsystem."""

    key: str = "git_storage.handlers.dispatch"
    layer: str = "vcs"
    active: bool = True
    tags: tuple[str, ...] = ("bare_layout", "pack_gc", "quota_guard")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_git_storage_handlers_dispatch(**overrides: object) -> GitStorageHandlersDispatch:
    """Build a GitStorageHandlersDispatch instance with optional metadata overrides."""
    return GitStorageHandlersDispatch(metadata=dict(overrides))
