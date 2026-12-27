"""AnvilGit domain package `registry_core`: Package coordinate parsing for PyPI, npm, Cargo, and OCI specs."""

from .contracts import RegistryCoreContract
from .exceptions import RegistryCoreError
from .types import RegistryCoreContext, RegistryCoreRecord

SUBMODULES: tuple[str, ...] = ("pypi", "npm", "cargo", "oci", "semver", "checksums", "index", "yanking")

__all__ = [
    "RegistryCoreContext",
    "RegistryCoreContract",
    "RegistryCoreError",
    "RegistryCoreRecord",
    "SUBMODULES",
]
