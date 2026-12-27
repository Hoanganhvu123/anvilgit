"""mcp_hub.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubBackendsLimits:
    """Structured limits record for the mcp_hub backends subsystem."""

    key: str = "mcp_hub.backends.limits"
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


def build_mcp_hub_backends_limits(**overrides: object) -> McpHubBackendsLimits:
    """Build a McpHubBackendsLimits instance with optional metadata overrides."""
    return McpHubBackendsLimits(metadata=dict(overrides))
