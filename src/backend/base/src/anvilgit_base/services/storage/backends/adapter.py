"""storage.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StorageBackendsAdapter:
    """Structured adapter record for the storage backends subsystem."""

    key: str = "storage.backends.adapter"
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


def build_storage_backends_adapter(**overrides: object) -> StorageBackendsAdapter:
    """Build a StorageBackendsAdapter instance with optional metadata overrides."""
    return StorageBackendsAdapter(metadata=dict(overrides))
