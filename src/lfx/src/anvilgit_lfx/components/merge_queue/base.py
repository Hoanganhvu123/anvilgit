"""Shared base descriptor for `merge_queue` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueComponentBase:
    """Metadata base for AnvilGit `merge_queue` nodes."""

    category: str = "merge_queue"
    display_name: str = "MergeQueue"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
