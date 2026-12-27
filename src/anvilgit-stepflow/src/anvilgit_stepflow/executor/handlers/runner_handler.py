"""Handler wrapper for `executor.runner`."""

from __future__ import annotations

from ..runner import ExecutorRunner


def handle_executor_runner(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `ExecutorRunner` with the provided execution context."""
    return ExecutorRunner().run(context)
