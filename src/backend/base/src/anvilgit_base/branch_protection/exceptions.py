"""Exception classes for AnvilGit `branch_protection`."""

from __future__ import annotations


class BranchProtectionError(Exception):
    """Raised when a `branch_protection` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "BRANCH_PROTECTION_ERROR") -> None:
        super().__init__(message)
        self.code = code
