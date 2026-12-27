"""worktrees.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesBackendsRegistry:
    """Structured registry record for the worktrees backends subsystem."""

    key: str = "worktrees.backends.registry"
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


def build_worktrees_backends_registry(**overrides: object) -> WorktreesBackendsRegistry:
    """Build a WorktreesBackendsRegistry instance with optional metadata overrides."""
    return WorktreesBackendsRegistry(metadata=dict(overrides))
