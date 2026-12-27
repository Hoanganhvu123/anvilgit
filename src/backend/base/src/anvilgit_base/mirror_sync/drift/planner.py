"""`mirror_sync.drift.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncDriftPlanner:
    """Handles `planner` responsibilities within `mirror_sync.drift`."""

    identifier: str = "mirror_sync.drift.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_drift_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `mirror_sync.drift`."""
    return MirrorSyncDriftPlanner().execute(item or {})
