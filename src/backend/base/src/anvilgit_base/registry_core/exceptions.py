"""Exception classes for AnvilGit `registry_core`."""

from __future__ import annotations


class RegistryCoreError(Exception):
    """Raised when a `registry_core` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "REGISTRY_CORE_ERROR") -> None:
        super().__init__(message)
        self.code = code
