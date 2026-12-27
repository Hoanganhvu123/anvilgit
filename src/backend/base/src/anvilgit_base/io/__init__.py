"""AnvilGit domain package `io`: Streaming I/O helpers, bounded readers, and checksummed writers."""

from .contracts import IoContract
from .exceptions import IoError
from .types import IoContext, IoRecord

SUBMODULES: tuple[str, ...] = ("streams", "buffers", "digests", "archive", "jsonl", "csv_safe", "tempfiles", "bounds")

__all__ = [
    "IoContext",
    "IoContract",
    "IoError",
    "IoRecord",
    "SUBMODULES",
]
