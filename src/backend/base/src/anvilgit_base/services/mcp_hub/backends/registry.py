"""mcp_hub.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubBackendsRegistry:
    """Structured registry record for the mcp_hub backends subsystem."""

    key: str = "mcp_hub.backends.registry"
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


def build_mcp_hub_backends_registry(**overrides: object) -> McpHubBackendsRegistry:
    """Build a McpHubBackendsRegistry instance with optional metadata overrides."""
    return McpHubBackendsRegistry(metadata=dict(overrides))
