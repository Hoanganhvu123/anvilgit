"""worktrees.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesPoliciesRules:
    """Structured rules record for the worktrees policies subsystem."""

    key: str = "worktrees.policies.rules"
    layer: str = "vcs"
    active: bool = True
    tags: tuple[str, ...] = ("agent_lease", "conflict_probe", "auto_prune")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_worktrees_policies_rules(**overrides: object) -> WorktreesPoliciesRules:
    """Build a WorktreesPoliciesRules instance with optional metadata overrides."""
    return WorktreesPoliciesRules(metadata=dict(overrides))
