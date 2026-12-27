"""Shared base descriptor for `git_ops` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitOpsComponentBase:
    """Metadata base for AnvilGit `git_ops` nodes."""

    category: str = "git_ops"
    display_name: str = "GitOps"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
