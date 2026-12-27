"""AnvilGit `depot` provider integration bundle."""

from .config_schema import DepotConfig
from .provider import DepotProvider

__all__ = ["DepotConfig", "DepotProvider"]
