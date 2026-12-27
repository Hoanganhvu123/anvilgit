"""worktrees.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesHandlersQueries:
    """Structured queries record for the worktrees handlers subsystem."""

    key: str = "worktrees.handlers.queries"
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


def build_worktrees_handlers_queries(**overrides: object) -> WorktreesHandlersQueries:
    """Build a WorktreesHandlersQueries instance with optional metadata overrides."""
    return WorktreesHandlersQueries(metadata=dict(overrides))
