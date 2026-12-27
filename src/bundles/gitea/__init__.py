"""AnvilGit `gitea` provider integration bundle."""

from .config_schema import GiteaConfig
from .provider import GiteaProvider

__all__ = ["GiteaConfig", "GiteaProvider"]
