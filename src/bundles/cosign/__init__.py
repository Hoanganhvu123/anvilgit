"""AnvilGit `cosign` provider integration bundle."""

from .config_schema import CosignConfig
from .provider import CosignProvider

__all__ = ["CosignConfig", "CosignProvider"]
