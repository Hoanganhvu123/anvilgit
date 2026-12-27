"""`schema.stacks.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SchemaStacksMapper:
    """Handles `mapper` responsibilities within `schema.stacks`."""

    identifier: str = "schema.stacks.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_schema_stacks_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `schema.stacks`."""
    return SchemaStacksMapper().execute(item or {})
