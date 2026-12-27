"""Notifications service package: Multi-channel trail gate, bisect ejection, and mirror drift alert routing."""

from .base import NotificationsBase
from .factory import create_notifications_service
from .service import NotificationsService
from .settings import NotificationsSettings
from .types import NotificationsSnapshot, NotificationsState

__all__ = [
    "NotificationsBase",
    "NotificationsService",
    "NotificationsSettings",
    "NotificationsSnapshot",
    "NotificationsState",
    "create_notifications_service",
]
