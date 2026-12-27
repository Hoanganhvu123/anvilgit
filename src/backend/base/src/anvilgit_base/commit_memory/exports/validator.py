"""`commit_memory.exports.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CommitMemoryExportsValidator:
    """Handles `validator` responsibilities within `commit_memory.exports`."""

    identifier: str = "commit_memory.exports.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_commit_memory_exports_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `commit_memory.exports`."""
    return CommitMemoryExportsValidator().execute(item or {})
