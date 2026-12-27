"""Tracing service package: OpenTelemetry span propagation across Smart HTTP, Trail Gates, and CI DAGs."""

from .base import TracingBase
from .factory import create_tracing_service
from .service import TracingService
from .settings import TracingSettings
from .types import TracingSnapshot, TracingState

__all__ = [
    "TracingBase",
    "TracingService",
    "TracingSettings",
    "TracingSnapshot",
    "TracingState",
    "create_tracing_service",
]
