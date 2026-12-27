"""AnvilGit domain package `inputs`: Typed component and pipeline input field descriptors."""

from .contracts import InputsContract
from .exceptions import InputsError
from .types import InputsContext, InputsRecord

SUBMODULES: tuple[str, ...] = ("text", "numeric", "choices", "secrets", "refs", "files", "lists", "mappings")

__all__ = [
    "InputsContext",
    "InputsContract",
    "InputsError",
    "InputsRecord",
    "SUBMODULES",
]
