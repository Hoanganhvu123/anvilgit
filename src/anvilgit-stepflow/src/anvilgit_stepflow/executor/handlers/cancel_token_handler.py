"""Handler wrapper for `executor.cancel_token`."""

from __future__ import annotations

from ..cancel_token import ExecutorCancelToken


def handle_executor_cancel_token(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `ExecutorCancelToken` with the provided execution context."""
    return ExecutorCancelToken().run(context)
