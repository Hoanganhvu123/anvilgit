"""`interface.registry.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class InterfaceRegistryValidator:
    """Handles `validator` responsibilities within `interface.registry`."""

    identifier: str = "interface.registry.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_interface_registry_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `interface.registry`."""
    return InterfaceRegistryValidator().execute(item or {})
