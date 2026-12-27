"""Handler wrapper for `dag.graph`."""

from __future__ import annotations

from ..graph import DagGraph


def handle_dag_graph(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `DagGraph` with the provided execution context."""
    return DagGraph().run(context)
