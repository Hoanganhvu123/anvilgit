"""`custom.meta.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CustomMetaValidator:
    """Handles `validator` responsibilities within `custom.meta`."""

    identifier: str = "custom.meta.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_custom_meta_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `custom.meta`."""
    return CustomMetaValidator().execute(item or {})
