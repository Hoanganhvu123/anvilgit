"""`bisect_engine.heuristics.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectEngineHeuristicsSpec:
    """Handles `spec` responsibilities within `bisect_engine.heuristics`."""

    identifier: str = "bisect_engine.heuristics.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_bisect_engine_heuristics_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `bisect_engine.heuristics`."""
    return BisectEngineHeuristicsSpec().execute(item or {})
