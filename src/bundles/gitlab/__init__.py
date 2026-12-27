"""AnvilGit `gitlab` provider integration bundle."""

from .config_schema import GitlabConfig
from .provider import GitlabProvider

__all__ = ["GitlabConfig", "GitlabProvider"]
