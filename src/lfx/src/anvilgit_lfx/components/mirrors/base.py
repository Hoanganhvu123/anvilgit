"""Shared base descriptor for `mirrors` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsComponentBase:
    """Metadata base for AnvilGit `mirrors` nodes."""

    category: str = "mirrors"
    display_name: str = "Mirrors"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
