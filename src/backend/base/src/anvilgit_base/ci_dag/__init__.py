"""AnvilGit domain package `ci_dag`: Selective DAG pipeline compiler and layer-aware job planner."""

from .contracts import CiDagContract
from .exceptions import CiDagError
from .types import CiDagContext, CiDagRecord

SUBMODULES: tuple[str, ...] = ("compiler", "graph", "stages", "matrix", "caching", "artifacts", "triggers", "logs")

__all__ = [
    "CiDagContext",
    "CiDagContract",
    "CiDagError",
    "CiDagRecord",
    "SUBMODULES",
]
