"""`diff_analysis.tamper.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisTamperRunner:
    """Handles `runner` responsibilities within `diff_analysis.tamper`."""

    identifier: str = "diff_analysis.tamper.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_tamper_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `diff_analysis.tamper`."""
    return DiffAnalysisTamperRunner().execute(item or {})
