"""`mirror_sync.conflicts.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncConflictsMapper:
    """Handles `mapper` responsibilities within `mirror_sync.conflicts`."""

    identifier: str = "mirror_sync.conflicts.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_conflicts_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `mirror_sync.conflicts`."""
    return MirrorSyncConflictsMapper().execute(item or {})
