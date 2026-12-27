"""`code_search.filters.audit_meta` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CodeSearchFiltersAuditMeta:
    """Handles `audit_meta` responsibilities within `code_search.filters`."""

    identifier: str = "code_search.filters.audit_meta"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_code_search_filters_audit_meta(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `audit_meta` logic for `code_search.filters`."""
    return CodeSearchFiltersAuditMeta().execute(item or {})
