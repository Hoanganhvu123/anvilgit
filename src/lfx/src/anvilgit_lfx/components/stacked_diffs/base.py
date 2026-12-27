"""Shared base descriptor for `stacked_diffs` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StackedDiffsComponentBase:
    """Metadata base for AnvilGit `stacked_diffs` nodes."""

    category: str = "stacked_diffs"
    display_name: str = "StackedDiffs"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
