"""settings.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsSchemasOutputs:
    """Structured outputs record for the settings schemas subsystem."""

    key: str = "settings.schemas.outputs"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("schema_check", "hot_reload", "diff_view")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_settings_schemas_outputs(**overrides: object) -> SettingsSchemasOutputs:
    """Build a SettingsSchemasOutputs instance with optional metadata overrides."""
    return SettingsSchemasOutputs(metadata=dict(overrides))
