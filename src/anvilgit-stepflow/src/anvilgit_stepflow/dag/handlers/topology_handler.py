"""Handler wrapper for `dag.topology`."""

from __future__ import annotations

from ..topology import DagTopology


def handle_dag_topology(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `DagTopology` with the provided execution context."""
    return DagTopology().run(context)
