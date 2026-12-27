"""git_storage.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStorageHandlersErrors:
    """Structured errors record for the git_storage handlers subsystem."""

    key: str = "git_storage.handlers.errors"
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


def build_git_storage_handlers_errors(**overrides: object) -> GitStorageHandlersErrors:
    """Build a GitStorageHandlersErrors instance with optional metadata overrides."""
    return GitStorageHandlersErrors(metadata=dict(overrides))
