"""settings.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsSchemasInputs:
    """Structured inputs record for the settings schemas subsystem."""

    key: str = "settings.schemas.inputs"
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


def build_settings_schemas_inputs(**overrides: object) -> SettingsSchemasInputs:
    """Build a SettingsSchemasInputs instance with optional metadata overrides."""
    return SettingsSchemasInputs(metadata=dict(overrides))
