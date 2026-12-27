"""MergeQueue service package: Speculative batch merge queue with atomic fast-forward promotion."""

from .base import MergeQueueBase
from .factory import create_merge_queue_service
from .service import MergeQueueService
from .settings import MergeQueueSettings
from .types import MergeQueueSnapshot, MergeQueueState

__all__ = [
    "MergeQueueBase",
    "MergeQueueService",
    "MergeQueueSettings",
    "MergeQueueSnapshot",
    "MergeQueueState",
    "create_merge_queue_service",
]
