"""`io.csv_safe.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class IoCsvSafePlanner:
    """Handles `planner` responsibilities within `io.csv_safe`."""

    identifier: str = "io.csv_safe.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_io_csv_safe_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `io.csv_safe`."""
    return IoCsvSafePlanner().execute(item or {})
