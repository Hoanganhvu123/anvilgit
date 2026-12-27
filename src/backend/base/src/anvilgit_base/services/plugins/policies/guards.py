"""plugins.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PluginsPoliciesGuards:
    """Structured guards record for the plugins policies subsystem."""

    key: str = "plugins.policies.guards"
    layer: str = "ext"
    active: bool = True
    tags: tuple[str, ...] = ("manifest_v1", "cap_sandbox", "version_pin")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_plugins_policies_guards(**overrides: object) -> PluginsPoliciesGuards:
    """Build a PluginsPoliciesGuards instance with optional metadata overrides."""
    return PluginsPoliciesGuards(metadata=dict(overrides))
