"""AnvilGit domain package `exceptions`: Structured forge exception taxonomy and HTTP status mappings."""

from .contracts import ExceptionsContract
from .exceptions import ExceptionsError
from .types import ExceptionsContext, ExceptionsRecord

SUBMODULES: tuple[str, ...] = ("vcs", "trails", "queue", "ci", "registry", "security", "mirrors", "mcp")

__all__ = [
    "ExceptionsContext",
    "ExceptionsContract",
    "ExceptionsError",
    "ExceptionsRecord",
    "SUBMODULES",
]
