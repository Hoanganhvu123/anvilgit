"""Factory helpers for constructing the AnvilGit search service."""

from __future__ import annotations

from .service import SearchService
from .settings import SearchSettings


def create_search_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> SearchService:
    """Create a configured SearchService instance."""
    settings = SearchSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return SearchService(settings=settings)
