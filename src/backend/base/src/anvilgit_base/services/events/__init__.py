"""Events service package: Internal domain event bus decoupling git pushes from trail and CI subscribers."""

from .base import EventsBase
from .factory import create_events_service
from .service import EventsService
from .settings import EventsSettings
from .types import EventsSnapshot, EventsState

__all__ = [
    "EventsBase",
    "EventsService",
    "EventsSettings",
    "EventsSnapshot",
    "EventsState",
    "create_events_service",
]
