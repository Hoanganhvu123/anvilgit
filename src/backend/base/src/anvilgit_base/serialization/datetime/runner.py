"""`serialization.datetime.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SerializationDatetimeRunner:
    """Handles `runner` responsibilities within `serialization.datetime`."""

    identifier: str = "serialization.datetime.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_serialization_datetime_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `serialization.datetime`."""
    return SerializationDatetimeRunner().execute(item or {})
