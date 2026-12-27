"""`diff_analysis.blame.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisBlameMapper:
    """Handles `mapper` responsibilities within `diff_analysis.blame`."""

    identifier: str = "diff_analysis.blame.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_blame_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `diff_analysis.blame`."""
    return DiffAnalysisBlameMapper().execute(item or {})
