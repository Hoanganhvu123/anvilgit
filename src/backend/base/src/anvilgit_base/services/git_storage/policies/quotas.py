"""git_storage.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStoragePoliciesQuotas:
    """Structured quotas record for the git_storage policies subsystem."""

    key: str = "git_storage.policies.quotas"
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


def build_git_storage_policies_quotas(**overrides: object) -> GitStoragePoliciesQuotas:
    """Build a GitStoragePoliciesQuotas instance with optional metadata overrides."""
    return GitStoragePoliciesQuotas(metadata=dict(overrides))
