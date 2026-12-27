"""git_storage.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitStoragePoliciesRules:
    """Structured rules record for the git_storage policies subsystem."""

    key: str = "git_storage.policies.rules"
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


def build_git_storage_policies_rules(**overrides: object) -> GitStoragePoliciesRules:
    """Build a GitStoragePoliciesRules instance with optional metadata overrides."""
    return GitStoragePoliciesRules(metadata=dict(overrides))
