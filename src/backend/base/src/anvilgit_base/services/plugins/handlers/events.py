"""plugins.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PluginsHandlersEvents:
    """Structured events record for the plugins handlers subsystem."""

    key: str = "plugins.handlers.events"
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


def build_plugins_handlers_events(**overrides: object) -> PluginsHandlersEvents:
    """Build a PluginsHandlersEvents instance with optional metadata overrides."""
    return PluginsHandlersEvents(metadata=dict(overrides))
