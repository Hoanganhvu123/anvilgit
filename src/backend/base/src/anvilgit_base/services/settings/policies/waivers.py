"""settings.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsPoliciesWaivers:
    """Structured waivers record for the settings policies subsystem."""

    key: str = "settings.policies.waivers"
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


def build_settings_policies_waivers(**overrides: object) -> SettingsPoliciesWaivers:
    """Build a SettingsPoliciesWaivers instance with optional metadata overrides."""
    return SettingsPoliciesWaivers(metadata=dict(overrides))
