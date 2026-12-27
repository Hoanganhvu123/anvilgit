"""Exception classes for AnvilGit `code_search`."""

from __future__ import annotations


class CodeSearchError(Exception):
    """Raised when a `code_search` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "CODE_SEARCH_ERROR") -> None:
        super().__init__(message)
        self.code = code
