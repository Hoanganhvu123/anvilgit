"""`load.checks.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadChecksPlanner:
    """Handles `planner` responsibilities within `load.checks`."""

    identifier: str = "load.checks.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_checks_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `load.checks`."""
    return LoadChecksPlanner().execute(item or {})
