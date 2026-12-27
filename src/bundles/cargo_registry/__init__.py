"""AnvilGit `cargo_registry` provider integration bundle."""

from .config_schema import CargoRegistryConfig
from .provider import CargoRegistryProvider

__all__ = ["CargoRegistryConfig", "CargoRegistryProvider"]
