"""`commit_memory.rebinding.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CommitMemoryRebindingSpec:
    """Handles `spec` responsibilities within `commit_memory.rebinding`."""

    identifier: str = "commit_memory.rebinding.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_commit_memory_rebinding_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `commit_memory.rebinding`."""
    return CommitMemoryRebindingSpec().execute(item or {})
