"""`load.env_bind.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadEnvBindMapper:
    """Handles `mapper` responsibilities within `load.env_bind`."""

    identifier: str = "load.env_bind.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_env_bind_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `load.env_bind`."""
    return LoadEnvBindMapper().execute(item or {})
