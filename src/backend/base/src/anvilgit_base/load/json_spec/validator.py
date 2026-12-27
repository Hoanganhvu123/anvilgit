"""`load.json_spec.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadJsonSpecValidator:
    """Handles `validator` responsibilities within `load.json_spec`."""

    identifier: str = "load.json_spec.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_json_spec_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `load.json_spec`."""
    return LoadJsonSpecValidator().execute(item or {})
