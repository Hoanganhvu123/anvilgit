"""`io.csv_safe.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class IoCsvSafeMapper:
    """Handles `mapper` responsibilities within `io.csv_safe`."""

    identifier: str = "io.csv_safe.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_io_csv_safe_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `io.csv_safe`."""
    return IoCsvSafeMapper().execute(item or {})
