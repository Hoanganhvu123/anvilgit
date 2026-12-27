"""Handler wrapper for `dag.cycles`."""

from __future__ import annotations

from ..cycles import DagCycles


def handle_dag_cycles(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `DagCycles` with the provided execution context."""
    return DagCycles().run(context)
