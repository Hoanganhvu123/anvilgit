"""Exception classes for AnvilGit `diff_analysis`."""

from __future__ import annotations


class DiffAnalysisError(Exception):
    """Raised when a `diff_analysis` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "DIFF_ANALYSIS_ERROR") -> None:
        super().__init__(message)
        self.code = code
