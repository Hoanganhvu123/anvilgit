"""`inputs.mappings.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class InputsMappingsSpec:
    """Handles `spec` responsibilities within `inputs.mappings`."""

    identifier: str = "inputs.mappings.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_inputs_mappings_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `inputs.mappings`."""
    return InputsMappingsSpec().execute(item or {})
