"""mcp_hub.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class McpHubPoliciesWaivers:
    """Structured waivers record for the mcp_hub policies subsystem."""

    key: str = "mcp_hub.policies.waivers"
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


def build_mcp_hub_policies_waivers(**overrides: object) -> McpHubPoliciesWaivers:
    """Build a McpHubPoliciesWaivers instance with optional metadata overrides."""
    return McpHubPoliciesWaivers(metadata=dict(overrides))
