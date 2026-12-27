"""AnvilGit `vercel` provider integration bundle."""

from .config_schema import VercelConfig
from .provider import VercelProvider

__all__ = ["VercelConfig", "VercelProvider"]
