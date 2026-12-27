"""plugins.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PluginsSchemasModels:
    """Structured models record for the plugins schemas subsystem."""

    key: str = "plugins.schemas.models"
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


def build_plugins_schemas_models(**overrides: object) -> PluginsSchemasModels:
    """Build a PluginsSchemasModels instance with optional metadata overrides."""
    return PluginsSchemasModels(metadata=dict(overrides))
