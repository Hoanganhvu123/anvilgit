"""Shared base descriptor for `mcp_tools` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpToolsComponentBase:
    """Metadata base for AnvilGit `mcp_tools` nodes."""

    category: str = "mcp_tools"
    display_name: str = "McpTools"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
