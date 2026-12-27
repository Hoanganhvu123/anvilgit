"""Shared base descriptor for `memory_graph` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphComponentBase:
    """Metadata base for AnvilGit `memory_graph` nodes."""

    category: str = "memory_graph"
    display_name: str = "MemoryGraph"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
