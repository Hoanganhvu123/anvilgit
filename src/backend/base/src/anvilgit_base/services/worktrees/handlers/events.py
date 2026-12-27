"""worktrees.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesHandlersEvents:
    """Structured events record for the worktrees handlers subsystem."""

    key: str = "worktrees.handlers.events"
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


def build_worktrees_handlers_events(**overrides: object) -> WorktreesHandlersEvents:
    """Build a WorktreesHandlersEvents instance with optional metadata overrides."""
    return WorktreesHandlersEvents(metadata=dict(overrides))
