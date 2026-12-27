"""`field_typing.scores.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FieldTypingScoresMapper:
    """Handles `mapper` responsibilities within `field_typing.scores`."""

    identifier: str = "field_typing.scores.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_field_typing_scores_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `field_typing.scores`."""
    return FieldTypingScoresMapper().execute(item or {})
