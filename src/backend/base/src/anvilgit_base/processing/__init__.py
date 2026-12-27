"""AnvilGit domain package `processing`: Batch diff transforms, token chunking, and artifact normalization."""

from .contracts import ProcessingContract
from .exceptions import ProcessingError
from .types import ProcessingContext, ProcessingRecord

SUBMODULES: tuple[str, ...] = ("diffs", "chunks", "tokens", "normalize", "dedupe", "compress", "redact", "summarize")

__all__ = [
    "ProcessingContext",
    "ProcessingContract",
    "ProcessingError",
    "ProcessingRecord",
    "SUBMODULES",
]
