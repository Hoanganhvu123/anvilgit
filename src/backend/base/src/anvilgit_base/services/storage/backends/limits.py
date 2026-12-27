"""storage.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StorageBackendsLimits:
    """Structured limits record for the storage backends subsystem."""

    key: str = "storage.backends.limits"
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


def build_storage_backends_limits(**overrides: object) -> StorageBackendsLimits:
    """Build a StorageBackendsLimits instance with optional metadata overrides."""
    return StorageBackendsLimits(metadata=dict(overrides))
