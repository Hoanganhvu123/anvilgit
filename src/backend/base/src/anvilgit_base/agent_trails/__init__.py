"""AnvilGit domain package `agent_trails`: Agent Trail lifecycle replacing legacy pull requests."""

from .contracts import AgentTrailsContract
from .exceptions import AgentTrailsError
from .types import AgentTrailsContext, AgentTrailsRecord

SUBMODULES: tuple[str, ...] = ("rubrics", "verdicts", "waivers", "comments", "timelines", "diff_maps", "gates", "snapshots")

__all__ = [
    "AgentTrailsContext",
    "AgentTrailsContract",
    "AgentTrailsError",
    "AgentTrailsRecord",
    "SUBMODULES",
]
