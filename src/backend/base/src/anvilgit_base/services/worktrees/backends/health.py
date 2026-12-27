"""worktrees.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesBackendsHealth:
    """Structured health record for the worktrees backends subsystem."""

    key: str = "worktrees.backends.health"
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


def build_worktrees_backends_health(**overrides: object) -> WorktreesBackendsHealth:
    """Build a WorktreesBackendsHealth instance with optional metadata overrides."""
    return WorktreesBackendsHealth(metadata=dict(overrides))
