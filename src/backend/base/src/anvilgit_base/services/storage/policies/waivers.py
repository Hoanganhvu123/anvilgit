"""storage.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StoragePoliciesWaivers:
    """Structured waivers record for the storage policies subsystem."""

    key: str = "storage.policies.waivers"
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


def build_storage_policies_waivers(**overrides: object) -> StoragePoliciesWaivers:
    """Build a StoragePoliciesWaivers instance with optional metadata overrides."""
    return StoragePoliciesWaivers(metadata=dict(overrides))
