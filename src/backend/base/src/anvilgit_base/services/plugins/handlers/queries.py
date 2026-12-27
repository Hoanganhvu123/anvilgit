"""plugins.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PluginsHandlersQueries:
    """Structured queries record for the plugins handlers subsystem."""

    key: str = "plugins.handlers.queries"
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


def build_plugins_handlers_queries(**overrides: object) -> PluginsHandlersQueries:
    """Build a PluginsHandlersQueries instance with optional metadata overrides."""
    return PluginsHandlersQueries(metadata=dict(overrides))
