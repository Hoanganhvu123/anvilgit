"""worktrees.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesHandlersDispatch:
    """Structured dispatch record for the worktrees handlers subsystem."""

    key: str = "worktrees.handlers.dispatch"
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


def build_worktrees_handlers_dispatch(**overrides: object) -> WorktreesHandlersDispatch:
    """Build a WorktreesHandlersDispatch instance with optional metadata overrides."""
    return WorktreesHandlersDispatch(metadata=dict(overrides))
