"""Shared base descriptor for `worktrees` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesComponentBase:
    """Metadata base for AnvilGit `worktrees` nodes."""

    category: str = "worktrees"
    display_name: str = "Worktrees"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
