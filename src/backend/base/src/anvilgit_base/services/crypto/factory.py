"""Factory helpers for constructing the AnvilGit crypto service."""

from __future__ import annotations

from .service import CryptoService
from .settings import CryptoSettings


def create_crypto_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> CryptoService:
    """Create a configured CryptoService instance."""
    settings = CryptoSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return CryptoService(settings=settings)
