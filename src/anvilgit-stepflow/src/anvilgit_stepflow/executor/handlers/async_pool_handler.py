"""Handler wrapper for `executor.async_pool`."""

from __future__ import annotations

from ..async_pool import ExecutorAsyncPool


def handle_executor_async_pool(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `ExecutorAsyncPool` with the provided execution context."""
    return ExecutorAsyncPool().run(context)
