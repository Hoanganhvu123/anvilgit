"""Handler wrapper for `dag.filters`."""

from __future__ import annotations

from ..filters import DagFilters


def handle_dag_filters(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `DagFilters` with the provided execution context."""
    return DagFilters().run(context)
