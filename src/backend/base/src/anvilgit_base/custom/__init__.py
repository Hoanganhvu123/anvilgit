"""AnvilGit domain package `custom`: Custom forge component framework and declarative input specs."""

from .contracts import CustomContract
from .exceptions import CustomError
from .types import CustomContext, CustomRecord

SUBMODULES: tuple[str, ...] = ("specs", "builders", "decorators", "introspect", "registry", "loaders", "validators", "meta")

__all__ = [
    "CustomContext",
    "CustomContract",
    "CustomError",
    "CustomRecord",
    "SUBMODULES",
]
