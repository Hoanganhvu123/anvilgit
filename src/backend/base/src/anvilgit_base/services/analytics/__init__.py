"""Analytics service package: Slop trend cohorts, bisect MTTR, assertion tamper rates, and runner utilization."""

from .base import AnalyticsBase
from .factory import create_analytics_service
from .service import AnalyticsService
from .settings import AnalyticsSettings
from .types import AnalyticsSnapshot, AnalyticsState

__all__ = [
    "AnalyticsBase",
    "AnalyticsService",
    "AnalyticsSettings",
    "AnalyticsSnapshot",
    "AnalyticsState",
    "create_analytics_service",
]
