"""Shared base descriptor for `ci_dag` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagComponentBase:
    """Metadata base for AnvilGit `ci_dag` nodes."""

    category: str = "ci_dag"
    display_name: str = "CiDag"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
