"""Handler wrapper for `executor.retry_policy`."""

from __future__ import annotations

from ..retry_policy import ExecutorRetryPolicy


def handle_executor_retry_policy(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `ExecutorRetryPolicy` with the provided execution context."""
    return ExecutorRetryPolicy().run(context)
