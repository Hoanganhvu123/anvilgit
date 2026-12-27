"""AnvilGit domain package `code_search`: Trigram, symbol, commit message, and change_id search engine."""

from .contracts import CodeSearchContract
from .exceptions import CodeSearchError
from .types import CodeSearchContext, CodeSearchRecord

SUBMODULES: tuple[str, ...] = ("lexer", "trigrams", "symbols", "ranking", "snippets", "filters", "index", "queries")

__all__ = [
    "CodeSearchContext",
    "CodeSearchContract",
    "CodeSearchError",
    "CodeSearchRecord",
    "SUBMODULES",
]
