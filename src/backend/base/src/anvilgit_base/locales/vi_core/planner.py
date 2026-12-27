"""`locales.vi_core.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LocalesViCorePlanner:
    """Handles `planner` responsibilities within `locales.vi_core`."""

    identifier: str = "locales.vi_core.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_locales_vi_core_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `locales.vi_core`."""
    return LocalesViCorePlanner().execute(item or {})
