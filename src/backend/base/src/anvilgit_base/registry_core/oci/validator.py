"""`registry_core.oci.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreOciValidator:
    """Handles `validator` responsibilities within `registry_core.oci`."""

    identifier: str = "registry_core.oci.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_oci_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `registry_core.oci`."""
    return RegistryCoreOciValidator().execute(item or {})
