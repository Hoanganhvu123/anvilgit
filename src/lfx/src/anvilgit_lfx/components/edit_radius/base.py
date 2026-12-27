"""Shared base descriptor for `edit_radius` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EditRadiusComponentBase:
    """Metadata base for AnvilGit `edit_radius` nodes."""

    category: str = "edit_radius"
    display_name: str = "EditRadius"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
