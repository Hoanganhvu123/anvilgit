"""AnvilGit `bors_queue` provider integration bundle."""

from .config_schema import BorsQueueConfig
from .provider import BorsQueueProvider

__all__ = ["BorsQueueConfig", "BorsQueueProvider"]
