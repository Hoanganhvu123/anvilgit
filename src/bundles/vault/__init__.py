"""AnvilGit `vault` provider integration bundle."""

from .config_schema import VaultConfig
from .provider import VaultProvider

__all__ = ["VaultConfig", "VaultProvider"]
