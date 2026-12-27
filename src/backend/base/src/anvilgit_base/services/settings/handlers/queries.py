"""settings.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsHandlersQueries:
    """Structured queries record for the settings handlers subsystem."""

    key: str = "settings.handlers.queries"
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


def build_settings_handlers_queries(**overrides: object) -> SettingsHandlersQueries:
    """Build a SettingsHandlersQueries instance with optional metadata overrides."""
    return SettingsHandlersQueries(metadata=dict(overrides))
