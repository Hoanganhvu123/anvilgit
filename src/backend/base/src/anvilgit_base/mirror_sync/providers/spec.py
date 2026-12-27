"""`mirror_sync.providers.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorSyncProvidersSpec:
    """Handles `spec` responsibilities within `mirror_sync.providers`."""

    identifier: str = "mirror_sync.providers.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_mirror_sync_providers_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `mirror_sync.providers`."""
    return MirrorSyncProvidersSpec().execute(item or {})
