"""AnvilGit domain package `interface`: Protocols and abstract contracts across AnvilGit subsystems."""

from .contracts import InterfaceContract
from .exceptions import InterfaceError
from .types import InterfaceContext, InterfaceRecord

SUBMODULES: tuple[str, ...] = ("storage", "vcs", "queue", "runners", "mirrors", "registry", "notify", "auth")

__all__ = [
    "InterfaceContext",
    "InterfaceContract",
    "InterfaceError",
    "InterfaceRecord",
    "SUBMODULES",
]
