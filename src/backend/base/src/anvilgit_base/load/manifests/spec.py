"""`load.manifests.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadManifestsSpec:
    """Handles `spec` responsibilities within `load.manifests`."""

    identifier: str = "load.manifests.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_manifests_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `load.manifests`."""
    return LoadManifestsSpec().execute(item or {})
