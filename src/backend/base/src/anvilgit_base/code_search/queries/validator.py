"""`code_search.queries.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CodeSearchQueriesValidator:
    """Handles `validator` responsibilities within `code_search.queries`."""

    identifier: str = "code_search.queries.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_code_search_queries_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `code_search.queries`."""
    return CodeSearchQueriesValidator().execute(item or {})
