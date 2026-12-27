"""settings.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsBackendsLimits:
    """Structured limits record for the settings backends subsystem."""

    key: str = "settings.backends.limits"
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


def build_settings_backends_limits(**overrides: object) -> SettingsBackendsLimits:
    """Build a SettingsBackendsLimits instance with optional metadata overrides."""
    return SettingsBackendsLimits(metadata=dict(overrides))
