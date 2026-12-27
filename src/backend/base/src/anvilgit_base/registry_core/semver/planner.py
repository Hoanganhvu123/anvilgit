"""`registry_core.semver.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreSemverPlanner:
    """Handles `planner` responsibilities within `registry_core.semver`."""

    identifier: str = "registry_core.semver.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_semver_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `registry_core.semver`."""
    return RegistryCoreSemverPlanner().execute(item or {})
