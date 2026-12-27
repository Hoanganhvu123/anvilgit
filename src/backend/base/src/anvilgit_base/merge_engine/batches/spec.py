"""`merge_engine.batches.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeEngineBatchesSpec:
    """Handles `spec` responsibilities within `merge_engine.batches`."""

    identifier: str = "merge_engine.batches.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_merge_engine_batches_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `merge_engine.batches`."""
    return MergeEngineBatchesSpec().execute(item or {})
