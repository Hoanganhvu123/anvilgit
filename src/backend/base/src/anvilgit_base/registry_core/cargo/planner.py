"""`registry_core.cargo.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreCargoPlanner:
    """Handles `planner` responsibilities within `registry_core.cargo`."""

    identifier: str = "registry_core.cargo.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_cargo_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `registry_core.cargo`."""
    return RegistryCoreCargoPlanner().execute(item or {})
