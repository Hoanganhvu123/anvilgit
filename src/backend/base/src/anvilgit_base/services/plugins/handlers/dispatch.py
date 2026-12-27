"""plugins.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PluginsHandlersDispatch:
    """Structured dispatch record for the plugins handlers subsystem."""

    key: str = "plugins.handlers.dispatch"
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


def build_plugins_handlers_dispatch(**overrides: object) -> PluginsHandlersDispatch:
    """Build a PluginsHandlersDispatch instance with optional metadata overrides."""
    return PluginsHandlersDispatch(metadata=dict(overrides))
