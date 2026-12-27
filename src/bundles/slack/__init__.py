"""AnvilGit `slack` provider integration bundle."""

from .config_schema import SlackConfig
from .provider import SlackProvider

__all__ = ["SlackConfig", "SlackProvider"]
