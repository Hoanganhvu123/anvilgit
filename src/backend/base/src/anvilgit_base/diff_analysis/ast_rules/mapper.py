"""`diff_analysis.ast_rules.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisAstRulesMapper:
    """Handles `mapper` responsibilities within `diff_analysis.ast_rules`."""

    identifier: str = "diff_analysis.ast_rules.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_ast_rules_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `diff_analysis.ast_rules`."""
    return DiffAnalysisAstRulesMapper().execute(item or {})
