"""AnvilGit domain package `graph`: Generic DAG execution graph supporting stacks and CI stages."""

from .contracts import GraphContract
from .exceptions import GraphError
from .types import GraphContext, GraphRecord

SUBMODULES: tuple[str, ...] = ("nodes", "edges", "topo", "cycles", "paths", "state", "viz", "runners")

__all__ = [
    "GraphContext",
    "GraphContract",
    "GraphError",
    "GraphRecord",
    "SUBMODULES",
]
