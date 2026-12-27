"""`diff_analysis.radius.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisRadiusSpec:
    """Handles `spec` responsibilities within `diff_analysis.radius`."""

    identifier: str = "diff_analysis.radius.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_radius_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `diff_analysis.radius`."""
    return DiffAnalysisRadiusSpec().execute(item or {})
