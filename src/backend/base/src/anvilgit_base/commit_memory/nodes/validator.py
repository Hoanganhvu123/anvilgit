"""`commit_memory.nodes.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CommitMemoryNodesValidator:
    """Handles `validator` responsibilities within `commit_memory.nodes`."""

    identifier: str = "commit_memory.nodes.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_commit_memory_nodes_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `commit_memory.nodes`."""
    return CommitMemoryNodesValidator().execute(item or {})
