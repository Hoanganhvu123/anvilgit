"""Shared base descriptor for `agent_trails` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsComponentBase:
    """Metadata base for AnvilGit `agent_trails` nodes."""

    category: str = "agent_trails"
    display_name: str = "AgentTrails"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
