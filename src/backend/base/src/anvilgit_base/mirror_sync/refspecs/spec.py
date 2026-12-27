"""`mirror_sync.refspecs.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncRefspecsSpec:
    """Handles `spec` responsibilities within `mirror_sync.refspecs`."""

    identifier: str = "mirror_sync.refspecs.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_refspecs_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `mirror_sync.refspecs`."""
    return MirrorSyncRefspecsSpec().execute(item or {})
