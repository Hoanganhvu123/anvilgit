"""mcp_hub.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubHandlersErrors:
    """Structured errors record for the mcp_hub handlers subsystem."""

    key: str = "mcp_hub.handlers.errors"
    layer: str = "agent"
    active: bool = True
    tags: tuple[str, ...] = ("tool_schema", "scope_check", "rate_cap")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_mcp_hub_handlers_errors(**overrides: object) -> McpHubHandlersErrors:
    """Build a McpHubHandlersErrors instance with optional metadata overrides."""
    return McpHubHandlersErrors(metadata=dict(overrides))
