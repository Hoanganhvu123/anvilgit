"""git_storage.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStorageSchemasModels:
    """Structured models record for the git_storage schemas subsystem."""

    key: str = "git_storage.schemas.models"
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


def build_git_storage_schemas_models(**overrides: object) -> GitStorageSchemasModels:
    """Build a GitStorageSchemasModels instance with optional metadata overrides."""
    return GitStorageSchemasModels(metadata=dict(overrides))
