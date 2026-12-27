"""AnvilGit domain package `events`: Domain event envelopes, topic routers, and replay schemas."""

from .contracts import EventsContract
from .exceptions import EventsError
from .types import EventsContext, EventsRecord

SUBMODULES: tuple[str, ...] = ("envelopes", "topics", "dispatch", "filters", "schemas", "replay", "dlq", "hooks")

__all__ = [
    "EventsContext",
    "EventsContract",
    "EventsError",
    "EventsRecord",
    "SUBMODULES",
]
