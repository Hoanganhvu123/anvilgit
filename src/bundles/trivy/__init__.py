"""AnvilGit `trivy` provider integration bundle."""

from .config_schema import TrivyConfig
from .provider import TrivyProvider

__all__ = ["TrivyConfig", "TrivyProvider"]
