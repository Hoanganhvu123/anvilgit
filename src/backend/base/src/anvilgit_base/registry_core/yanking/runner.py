"""`registry_core.yanking.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreYankingRunner:
    """Handles `runner` responsibilities within `registry_core.yanking`."""

    identifier: str = "registry_core.yanking.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_yanking_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `registry_core.yanking`."""
    return RegistryCoreYankingRunner().execute(item or {})
