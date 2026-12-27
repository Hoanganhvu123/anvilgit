"""`custom.decorators.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CustomDecoratorsSpec:
    """Handles `spec` responsibilities within `custom.decorators`."""

    identifier: str = "custom.decorators.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_custom_decorators_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `custom.decorators`."""
    return CustomDecoratorsSpec().execute(item or {})
