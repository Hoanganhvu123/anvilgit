"""mcp_hub.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubSchemasOutputs:
    """Structured outputs record for the mcp_hub schemas subsystem."""

    key: str = "mcp_hub.schemas.outputs"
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


def build_mcp_hub_schemas_outputs(**overrides: object) -> McpHubSchemasOutputs:
    """Build a McpHubSchemasOutputs instance with optional metadata overrides."""
    return McpHubSchemasOutputs(metadata=dict(overrides))
