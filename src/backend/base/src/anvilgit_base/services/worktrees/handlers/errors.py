"""worktrees.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesHandlersErrors:
    """Structured errors record for the worktrees handlers subsystem."""

    key: str = "worktrees.handlers.errors"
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


def build_worktrees_handlers_errors(**overrides: object) -> WorktreesHandlersErrors:
    """Build a WorktreesHandlersErrors instance with optional metadata overrides."""
    return WorktreesHandlersErrors(metadata=dict(overrides))
