"""`ai_evals.reports.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AiEvalsReportsPlanner:
    """Handles `planner` responsibilities within `ai_evals.reports`."""

    identifier: str = "ai_evals.reports.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ai_evals_reports_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `ai_evals.reports`."""
    return AiEvalsReportsPlanner().execute(item or {})
