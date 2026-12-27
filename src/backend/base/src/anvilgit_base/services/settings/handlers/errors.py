"""settings.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsHandlersErrors:
    """Structured errors record for the settings handlers subsystem."""

    key: str = "settings.handlers.errors"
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


def build_settings_handlers_errors(**overrides: object) -> SettingsHandlersErrors:
    """Build a SettingsHandlersErrors instance with optional metadata overrides."""
    return SettingsHandlersErrors(metadata=dict(overrides))
