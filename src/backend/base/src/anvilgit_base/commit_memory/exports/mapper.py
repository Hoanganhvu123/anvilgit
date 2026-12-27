"""`commit_memory.exports.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CommitMemoryExportsMapper:
    """Handles `mapper` responsibilities within `commit_memory.exports`."""

    identifier: str = "commit_memory.exports.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_commit_memory_exports_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `commit_memory.exports`."""
    return CommitMemoryExportsMapper().execute(item or {})
