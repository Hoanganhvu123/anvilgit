"""`field_typing.globs.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FieldTypingGlobsSpec:
    """Handles `spec` responsibilities within `field_typing.globs`."""

    identifier: str = "field_typing.globs.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_field_typing_globs_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `field_typing.globs`."""
    return FieldTypingGlobsSpec().execute(item or {})
