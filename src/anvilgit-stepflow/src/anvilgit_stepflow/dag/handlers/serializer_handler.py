"""Handler wrapper for `dag.serializer`."""

from __future__ import annotations

from ..serializer import DagSerializer


def handle_dag_serializer(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `DagSerializer` with the provided execution context."""
    return DagSerializer().run(context)
