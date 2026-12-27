"""AnvilGit `npm_registry` provider integration bundle."""

from .config_schema import NpmRegistryConfig
from .provider import NpmRegistryProvider

__all__ = ["NpmRegistryConfig", "NpmRegistryProvider"]
