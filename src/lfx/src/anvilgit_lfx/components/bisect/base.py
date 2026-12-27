"""Shared base descriptor for `bisect` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectComponentBase:
    """Metadata base for AnvilGit `bisect` nodes."""

    category: str = "bisect"
    display_name: str = "Bisect"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
