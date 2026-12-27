"""`code_search.filters.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CodeSearchFiltersValidator:
    """Handles `validator` responsibilities within `code_search.filters`."""

    identifier: str = "code_search.filters.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_code_search_filters_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `code_search.filters`."""
    return CodeSearchFiltersValidator().execute(item or {})
