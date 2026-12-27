"""Handler wrapper for `dag.layers`."""

from __future__ import annotations

from ..layers import DagLayers


def handle_dag_layers(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `DagLayers` with the provided execution context."""
    return DagLayers().run(context)
