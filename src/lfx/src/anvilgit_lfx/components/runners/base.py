"""Shared base descriptor for `runners` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RunnersComponentBase:
    """Metadata base for AnvilGit `runners` nodes."""

    category: str = "runners"
    display_name: str = "Runners"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
