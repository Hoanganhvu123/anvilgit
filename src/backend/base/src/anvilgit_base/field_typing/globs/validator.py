"""`field_typing.globs.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FieldTypingGlobsValidator:
    """Handles `validator` responsibilities within `field_typing.globs`."""

    identifier: str = "field_typing.globs.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_field_typing_globs_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `field_typing.globs`."""
    return FieldTypingGlobsValidator().execute(item or {})
