"""Trails service package: Agent Trail lifecycle replacing PRs with rubric, tamper, and edit-radius checks."""

from .base import TrailsBase
from .factory import create_trails_service
from .service import TrailsService
from .settings import TrailsSettings
from .types import TrailsSnapshot, TrailsState

__all__ = [
    "TrailsBase",
    "TrailsService",
    "TrailsSettings",
    "TrailsSnapshot",
    "TrailsState",
    "create_trails_service",
]
