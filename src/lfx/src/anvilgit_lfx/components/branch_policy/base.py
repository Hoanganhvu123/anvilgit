"""Shared base descriptor for `branch_policy` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchPolicyComponentBase:
    """Metadata base for AnvilGit `branch_policy` nodes."""

    category: str = "branch_policy"
    display_name: str = "BranchPolicy"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
