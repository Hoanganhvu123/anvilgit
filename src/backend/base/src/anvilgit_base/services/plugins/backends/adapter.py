"""plugins.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PluginsBackendsAdapter:
    """Structured adapter record for the plugins backends subsystem."""

    key: str = "plugins.backends.adapter"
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


def build_plugins_backends_adapter(**overrides: object) -> PluginsBackendsAdapter:
    """Build a PluginsBackendsAdapter instance with optional metadata overrides."""
    return PluginsBackendsAdapter(metadata=dict(overrides))
