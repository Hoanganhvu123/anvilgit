"""`mirror_sync.discovery.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncDiscoveryRunner:
    """Handles `runner` responsibilities within `mirror_sync.discovery`."""

    identifier: str = "mirror_sync.discovery.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_discovery_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `mirror_sync.discovery`."""
    return MirrorSyncDiscoveryRunner().execute(item or {})
