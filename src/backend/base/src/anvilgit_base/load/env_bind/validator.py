"""`load.env_bind.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadEnvBindValidator:
    """Handles `validator` responsibilities within `load.env_bind`."""

    identifier: str = "load.env_bind.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_load_env_bind_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `load.env_bind`."""
    return LoadEnvBindValidator().execute(item or {})
