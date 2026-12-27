"""State service package: Ephemeral coordination state for leader leases, bisect midpoints, and locks."""

from .base import StateBase
from .factory import create_state_service
from .service import StateService
from .settings import StateSettings
from .types import StateSnapshot, StateState

__all__ = [
    "StateBase",
    "StateService",
    "StateSettings",
    "StateSnapshot",
    "StateState",
    "create_state_service",
]
