"""`serialization.datetime.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SerializationDatetimeMapper:
    """Handles `mapper` responsibilities within `serialization.datetime`."""

    identifier: str = "serialization.datetime.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_serialization_datetime_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `serialization.datetime`."""
    return SerializationDatetimeMapper().execute(item or {})
