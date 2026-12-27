"""AnvilGit domain package `diff_analysis`: Unified diff parsing, AST slop detection, and tamper heuristics."""

from .contracts import DiffAnalysisContract
from .exceptions import DiffAnalysisError
from .types import DiffAnalysisContext, DiffAnalysisRecord

SUBMODULES: tuple[str, ...] = ("hunks", "ast_rules", "tamper", "radius", "blame", "renames", "binary", "stats")

__all__ = [
    "DiffAnalysisContext",
    "DiffAnalysisContract",
    "DiffAnalysisError",
    "DiffAnalysisRecord",
    "SUBMODULES",
]
