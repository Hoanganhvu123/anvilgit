"""settings.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SettingsPoliciesQuotas:
    """Structured quotas record for the settings policies subsystem."""

    key: str = "settings.policies.quotas"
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


def build_settings_policies_quotas(**overrides: object) -> SettingsPoliciesQuotas:
    """Build a SettingsPoliciesQuotas instance with optional metadata overrides."""
    return SettingsPoliciesQuotas(metadata=dict(overrides))
