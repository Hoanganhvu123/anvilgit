"""`code_search.trigrams.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CodeSearchTrigramsMapper:
    """Handles `mapper` responsibilities within `code_search.trigrams`."""

    identifier: str = "code_search.trigrams.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_code_search_trigrams_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `code_search.trigrams`."""
    return CodeSearchTrigramsMapper().execute(item or {})
