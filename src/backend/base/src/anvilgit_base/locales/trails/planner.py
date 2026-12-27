"""`locales.trails.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LocalesTrailsPlanner:
    """Handles `planner` responsibilities within `locales.trails`."""

    identifier: str = "locales.trails.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_locales_trails_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `locales.trails`."""
    return LocalesTrailsPlanner().execute(item or {})
