"""storage.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StorageHandlersErrors:
    """Structured errors record for the storage handlers subsystem."""

    key: str = "storage.handlers.errors"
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


def build_storage_handlers_errors(**overrides: object) -> StorageHandlersErrors:
    """Build a StorageHandlersErrors instance with optional metadata overrides."""
    return StorageHandlersErrors(metadata=dict(overrides))
