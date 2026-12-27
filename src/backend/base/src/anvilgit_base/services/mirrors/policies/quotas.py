"""mirrors.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsPoliciesQuotas:
    """Structured quotas record for the mirrors policies subsystem."""

    key: str = "mirrors.policies.quotas"
    layer: str = "sync"
    active: bool = True
    tags: tuple[str, ...] = ("pull_mirror", "push_mirror", "ref_filter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_mirrors_policies_quotas(**overrides: object) -> MirrorsPoliciesQuotas:
    """Build a MirrorsPoliciesQuotas instance with optional metadata overrides."""
    return MirrorsPoliciesQuotas(metadata=dict(overrides))
