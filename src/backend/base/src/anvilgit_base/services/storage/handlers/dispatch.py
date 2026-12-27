"""storage.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StorageHandlersDispatch:
    """Structured dispatch record for the storage handlers subsystem."""

    key: str = "storage.handlers.dispatch"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("local_fs", "s3_compatible", "sha256_etag")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_storage_handlers_dispatch(**overrides: object) -> StorageHandlersDispatch:
    """Build a StorageHandlersDispatch instance with optional metadata overrides."""
    return StorageHandlersDispatch(metadata=dict(overrides))
