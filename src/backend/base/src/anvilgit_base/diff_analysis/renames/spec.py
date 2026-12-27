"""`diff_analysis.renames.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisRenamesSpec:
    """Handles `spec` responsibilities within `diff_analysis.renames`."""

    identifier: str = "diff_analysis.renames.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_renames_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `diff_analysis.renames`."""
    return DiffAnalysisRenamesSpec().execute(item or {})
