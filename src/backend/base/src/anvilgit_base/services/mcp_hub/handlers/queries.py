"""mcp_hub.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubHandlersQueries:
    """Structured queries record for the mcp_hub handlers subsystem."""

    key: str = "mcp_hub.handlers.queries"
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


def build_mcp_hub_handlers_queries(**overrides: object) -> McpHubHandlersQueries:
    """Build a McpHubHandlersQueries instance with optional metadata overrides."""
    return McpHubHandlersQueries(metadata=dict(overrides))
