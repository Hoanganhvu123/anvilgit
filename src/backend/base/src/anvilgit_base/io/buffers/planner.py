"""`io.buffers.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class IoBuffersPlanner:
    """Handles `planner` responsibilities within `io.buffers`."""

    identifier: str = "io.buffers.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_io_buffers_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `io.buffers`."""
    return IoBuffersPlanner().execute(item or {})
