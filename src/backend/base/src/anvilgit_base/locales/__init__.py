"""AnvilGit domain package `locales`: Bilingual EN/VI UI and error message catalogs."""

from .contracts import LocalesContract
from .exceptions import LocalesError
from .types import LocalesContext, LocalesRecord

SUBMODULES: tuple[str, ...] = ("en_core", "vi_core", "trails", "queue", "ci", "security", "registry", "errors")

__all__ = [
    "LocalesContext",
    "LocalesContract",
    "LocalesError",
    "LocalesRecord",
    "SUBMODULES",
]
