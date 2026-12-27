"""`merge_engine.lanes.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeEngineLanesMapper:
    """Handles `mapper` responsibilities within `merge_engine.lanes`."""

    identifier: str = "merge_engine.lanes.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_merge_engine_lanes_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `merge_engine.lanes`."""
    return MergeEngineLanesMapper().execute(item or {})
