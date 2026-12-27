"""`load.manifests.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadManifestsValidator:
    """Handles `validator` responsibilities within `load.manifests`."""

    identifier: str = "load.manifests.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_manifests_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `load.manifests`."""
    return LoadManifestsValidator().execute(item or {})
