"""Handler wrapper for `steps.git_diff`."""

from __future__ import annotations

from ..git_diff import StepsGitDiff


def handle_steps_git_diff(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsGitDiff` with the provided execution context."""
    return StepsGitDiff().run(context)
