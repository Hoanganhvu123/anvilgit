"""git_storage.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStorageBackendsRegistry:
    """Structured registry record for the git_storage backends subsystem."""

    key: str = "git_storage.backends.registry"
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


def build_git_storage_backends_registry(**overrides: object) -> GitStorageBackendsRegistry:
    """Build a GitStorageBackendsRegistry instance with optional metadata overrides."""
    return GitStorageBackendsRegistry(metadata=dict(overrides))
