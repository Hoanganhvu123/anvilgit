"""storage.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StorageSchemasOutputs:
    """Structured outputs record for the storage schemas subsystem."""

    key: str = "storage.schemas.outputs"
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


def build_storage_schemas_outputs(**overrides: object) -> StorageSchemasOutputs:
    """Build a StorageSchemasOutputs instance with optional metadata overrides."""
    return StorageSchemasOutputs(metadata=dict(overrides))
