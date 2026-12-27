"""Handler wrapper for `worker.lease`."""

from __future__ import annotations

from ..lease import WorkerLease


def handle_worker_lease(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `WorkerLease` with the provided execution context."""
    return WorkerLease().run(context)
