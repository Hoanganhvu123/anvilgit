"""Exception classes for AnvilGit `events`."""

from __future__ import annotations


class EventsError(Exception):
    """Raised when a `events` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "EVENTS_ERROR") -> None:
        super().__init__(message)
        self.code = code
