"""Handler wrapper for `executor.checkpoints`."""

from __future__ import annotations

from ..checkpoints import ExecutorCheckpoints


def handle_executor_checkpoints(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `ExecutorCheckpoints` with the provided execution context."""
    return ExecutorCheckpoints().run(context)
