"""Handler wrapper for `worker.heartbeat`."""

from __future__ import annotations

from ..heartbeat import WorkerHeartbeat


def handle_worker_heartbeat(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `WorkerHeartbeat` with the provided execution context."""
    return WorkerHeartbeat().run(context)
