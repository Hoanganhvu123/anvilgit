"""Handler wrapper for `executor.dry_run`."""

from __future__ import annotations

from ..dry_run import ExecutorDryRun


def handle_executor_dry_run(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `ExecutorDryRun` with the provided execution context."""
    return ExecutorDryRun().run(context)
