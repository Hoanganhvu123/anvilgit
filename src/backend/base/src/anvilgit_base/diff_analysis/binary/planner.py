"""`diff_analysis.binary.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisBinaryPlanner:
    """Handles `planner` responsibilities within `diff_analysis.binary`."""

    identifier: str = "diff_analysis.binary.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_binary_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `diff_analysis.binary`."""
    return DiffAnalysisBinaryPlanner().execute(item or {})
