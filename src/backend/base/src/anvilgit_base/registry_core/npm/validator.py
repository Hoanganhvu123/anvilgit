"""`registry_core.npm.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreNpmValidator:
    """Handles `validator` responsibilities within `registry_core.npm`."""

    identifier: str = "registry_core.npm.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_npm_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `registry_core.npm`."""
    return RegistryCoreNpmValidator().execute(item or {})
