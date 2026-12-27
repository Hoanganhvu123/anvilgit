"""storage.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StorageSchemasModels:
    """Structured models record for the storage schemas subsystem."""

    key: str = "storage.schemas.models"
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


def build_storage_schemas_models(**overrides: object) -> StorageSchemasModels:
    """Build a StorageSchemasModels instance with optional metadata overrides."""
    return StorageSchemasModels(metadata=dict(overrides))
