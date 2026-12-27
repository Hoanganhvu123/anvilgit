"""AnvilGit `rustfs` provider integration bundle."""

from .config_schema import RustfsConfig
from .provider import RustfsProvider

__all__ = ["RustfsConfig", "RustfsProvider"]
