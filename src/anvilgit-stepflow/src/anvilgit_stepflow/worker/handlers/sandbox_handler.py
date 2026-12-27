"""Handler wrapper for `worker.sandbox`."""

from __future__ import annotations

from ..sandbox import WorkerSandbox


def handle_worker_sandbox(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `WorkerSandbox` with the provided execution context."""
    return WorkerSandbox().run(context)
