"""Exception classes for AnvilGit `ci_dag`."""

from __future__ import annotations


class CiDagError(Exception):
    """Raised when a `ci_dag` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "CI_DAG_ERROR") -> None:
        super().__init__(message)
        self.code = code
