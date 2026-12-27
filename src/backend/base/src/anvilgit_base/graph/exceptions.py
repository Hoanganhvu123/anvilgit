"""Exception classes for AnvilGit `graph`."""

from __future__ import annotations


class GraphError(Exception):
    """Raised when a `graph` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "GRAPH_ERROR") -> None:
        super().__init__(message)
        self.code = code
