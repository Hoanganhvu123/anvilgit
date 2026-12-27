"""`registry_core.cargo.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreCargoRunner:
    """Handles `runner` responsibilities within `registry_core.cargo`."""

    identifier: str = "registry_core.cargo.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_cargo_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `registry_core.cargo`."""
    return RegistryCoreCargoRunner().execute(item or {})
