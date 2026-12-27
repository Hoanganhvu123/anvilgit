"""`registry_core.checksums.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCoreChecksumsSpec:
    """Handles `spec` responsibilities within `registry_core.checksums`."""

    identifier: str = "registry_core.checksums.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_registry_core_checksums_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `registry_core.checksums`."""
    return RegistryCoreChecksumsSpec().execute(item or {})
