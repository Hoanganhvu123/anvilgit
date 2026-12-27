"""mcp_hub.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubBackendsHealth:
    """Structured health record for the mcp_hub backends subsystem."""

    key: str = "mcp_hub.backends.health"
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


def build_mcp_hub_backends_health(**overrides: object) -> McpHubBackendsHealth:
    """Build a McpHubBackendsHealth instance with optional metadata overrides."""
    return McpHubBackendsHealth(metadata=dict(overrides))
