"""Exception classes for AnvilGit `ai_evals`."""

from __future__ import annotations


class AiEvalsError(Exception):
    """Raised when a `ai_evals` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "AI_EVALS_ERROR") -> None:
        super().__init__(message)
        self.code = code
