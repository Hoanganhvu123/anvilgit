"""`mirror_sync.discovery.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncDiscoveryPlanner:
    """Handles `planner` responsibilities within `mirror_sync.discovery`."""

    identifier: str = "mirror_sync.discovery.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_discovery_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `mirror_sync.discovery`."""
    return MirrorSyncDiscoveryPlanner().execute(item or {})
