"""settings.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsBackendsRegistry:
    """Structured registry record for the settings backends subsystem."""

    key: str = "settings.backends.registry"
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


def build_settings_backends_registry(**overrides: object) -> SettingsBackendsRegistry:
    """Build a SettingsBackendsRegistry instance with optional metadata overrides."""
    return SettingsBackendsRegistry(metadata=dict(overrides))
