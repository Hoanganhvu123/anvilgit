"""AnvilGit `nix` provider integration bundle."""

from .config_schema import NixConfig
from .provider import NixProvider

__all__ = ["NixConfig", "NixProvider"]
