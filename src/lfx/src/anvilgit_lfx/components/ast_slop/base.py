"""Shared base descriptor for `ast_slop` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AstSlopComponentBase:
    """Metadata base for AnvilGit `ast_slop` nodes."""

    category: str = "ast_slop"
    display_name: str = "AstSlop"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
