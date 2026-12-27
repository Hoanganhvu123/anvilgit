"""`locales.en_core.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LocalesEnCoreSpec:
    """Handles `spec` responsibilities within `locales.en_core`."""

    identifier: str = "locales.en_core.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_locales_en_core_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `locales.en_core`."""
    return LocalesEnCoreSpec().execute(item or {})
