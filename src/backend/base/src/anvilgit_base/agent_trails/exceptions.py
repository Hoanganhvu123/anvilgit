"""Exception classes for AnvilGit `agent_trails`."""

from __future__ import annotations


class AgentTrailsError(Exception):
    """Raised when a `agent_trails` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "AGENT_TRAILS_ERROR") -> None:
        super().__init__(message)
        self.code = code
