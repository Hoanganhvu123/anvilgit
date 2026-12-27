"""`code_search.snippets.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CodeSearchSnippetsSpec:
    """Handles `spec` responsibilities within `code_search.snippets`."""

    identifier: str = "code_search.snippets.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_code_search_snippets_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `code_search.snippets`."""
    return CodeSearchSnippetsSpec().execute(item or {})
