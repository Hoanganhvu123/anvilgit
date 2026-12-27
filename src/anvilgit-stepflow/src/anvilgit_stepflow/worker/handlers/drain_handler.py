"""Handler wrapper for `worker.drain`."""

from __future__ import annotations

from ..drain import WorkerDrain


def handle_worker_drain(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `WorkerDrain` with the provided execution context."""
    return WorkerDrain().run(context)
