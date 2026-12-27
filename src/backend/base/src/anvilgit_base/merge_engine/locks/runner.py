"""`merge_engine.locks.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeEngineLocksRunner:
    """Handles `runner` responsibilities within `merge_engine.locks`."""

    identifier: str = "merge_engine.locks.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_merge_engine_locks_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `merge_engine.locks`."""
    return MergeEngineLocksRunner().execute(item or {})
