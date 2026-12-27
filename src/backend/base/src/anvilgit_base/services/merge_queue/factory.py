"""Factory helpers for constructing the AnvilGit merge_queue service."""

from __future__ import annotations

from .service import MergeQueueService
from .settings import MergeQueueSettings


def create_merge_queue_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> MergeQueueService:
    """Create a configured MergeQueueService instance."""
    settings = MergeQueueSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return MergeQueueService(settings=settings)
