"""`diff_analysis.binary.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DiffAnalysisBinaryRunner:
    """Handles `runner` responsibilities within `diff_analysis.binary`."""

    identifier: str = "diff_analysis.binary.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_diff_analysis_binary_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `diff_analysis.binary`."""
    return DiffAnalysisBinaryRunner().execute(item or {})
