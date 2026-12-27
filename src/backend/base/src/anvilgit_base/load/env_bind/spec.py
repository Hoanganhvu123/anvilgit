"""`load.env_bind.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadEnvBindSpec:
    """Handles `spec` responsibilities within `load.env_bind`."""

    identifier: str = "load.env_bind.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_env_bind_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `load.env_bind`."""
    return LoadEnvBindSpec().execute(item or {})
