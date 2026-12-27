"""`mirror_sync.push.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncPushPlanner:
    """Handles `planner` responsibilities within `mirror_sync.push`."""

    identifier: str = "mirror_sync.push.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_push_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `mirror_sync.push`."""
    return MirrorSyncPushPlanner().execute(item or {})
