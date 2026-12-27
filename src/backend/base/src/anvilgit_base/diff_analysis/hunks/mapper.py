"""`diff_analysis.hunks.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisHunksMapper:
    """Handles `mapper` responsibilities within `diff_analysis.hunks`."""

    identifier: str = "diff_analysis.hunks.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_hunks_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `diff_analysis.hunks`."""
    return DiffAnalysisHunksMapper().execute(item or {})
