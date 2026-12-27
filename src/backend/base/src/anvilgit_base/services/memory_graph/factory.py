"""Factory helpers for constructing the AnvilGit memory_graph service."""

from __future__ import annotations

from .service import MemoryGraphService
from .settings import MemoryGraphSettings


def create_memory_graph_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> MemoryGraphService:
    """Create a configured MemoryGraphService instance."""
    settings = MemoryGraphSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return MemoryGraphService(settings=settings)
