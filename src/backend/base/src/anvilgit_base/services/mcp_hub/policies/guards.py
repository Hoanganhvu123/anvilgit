"""mcp_hub.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubPoliciesGuards:
    """Structured guards record for the mcp_hub policies subsystem."""

    key: str = "mcp_hub.policies.guards"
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


def build_mcp_hub_policies_guards(**overrides: object) -> McpHubPoliciesGuards:
    """Build a McpHubPoliciesGuards instance with optional metadata overrides."""
    return McpHubPoliciesGuards(metadata=dict(overrides))
