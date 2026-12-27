"""git_storage.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStoragePoliciesWaivers:
    """Structured waivers record for the git_storage policies subsystem."""

    key: str = "git_storage.policies.waivers"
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


def build_git_storage_policies_waivers(**overrides: object) -> GitStoragePoliciesWaivers:
    """Build a GitStoragePoliciesWaivers instance with optional metadata overrides."""
    return GitStoragePoliciesWaivers(metadata=dict(overrides))
