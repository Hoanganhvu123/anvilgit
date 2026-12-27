"""worktrees.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesBackendsLimits:
    """Structured limits record for the worktrees backends subsystem."""

    key: str = "worktrees.backends.limits"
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


def build_worktrees_backends_limits(**overrides: object) -> WorktreesBackendsLimits:
    """Build a WorktreesBackendsLimits instance with optional metadata overrides."""
    return WorktreesBackendsLimits(metadata=dict(overrides))
