"""`mirror_sync.conflicts.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncConflictsValidator:
    """Handles `validator` responsibilities within `mirror_sync.conflicts`."""

    identifier: str = "mirror_sync.conflicts.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_conflicts_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `mirror_sync.conflicts`."""
    return MirrorSyncConflictsValidator().execute(item or {})
