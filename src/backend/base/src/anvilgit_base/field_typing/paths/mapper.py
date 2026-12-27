"""`field_typing.paths.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FieldTypingPathsMapper:
    """Handles `mapper` responsibilities within `field_typing.paths`."""

    identifier: str = "field_typing.paths.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_field_typing_paths_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `field_typing.paths`."""
    return FieldTypingPathsMapper().execute(item or {})
