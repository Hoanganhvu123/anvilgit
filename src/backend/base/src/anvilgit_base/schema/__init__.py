"""AnvilGit domain package `schema`: Canonical Pydantic-free dataclass schemas and JSON converters."""

from .contracts import SchemaContract
from .exceptions import SchemaError
from .types import SchemaContext, SchemaRecord

SUBMODULES: tuple[str, ...] = ("repos", "trails", "stacks", "queue", "ci", "packages", "security", "mirrors")

__all__ = [
    "SchemaContext",
    "SchemaContract",
    "SchemaError",
    "SchemaRecord",
    "SUBMODULES",
]
