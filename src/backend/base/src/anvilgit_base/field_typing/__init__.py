"""AnvilGit domain package `field_typing`: Reusable domain type definitions and runtime type guards."""

from .contracts import FieldTypingContract
from .exceptions import FieldTypingError
from .types import FieldTypingContext, FieldTypingRecord

SUBMODULES: tuple[str, ...] = ("git_refs", "oids", "slugs", "paths", "globs", "times", "scores", "limits")

__all__ = [
    "FieldTypingContext",
    "FieldTypingContract",
    "FieldTypingError",
    "FieldTypingRecord",
    "SUBMODULES",
]
