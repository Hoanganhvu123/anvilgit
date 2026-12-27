"""Exception classes for AnvilGit `inputs`."""

from __future__ import annotations


class InputsError(Exception):
    """Raised when a `inputs` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "INPUTS_ERROR") -> None:
        super().__init__(message)
        self.code = code
