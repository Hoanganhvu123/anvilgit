"""AnvilGit `bazel` provider integration bundle."""

from .config_schema import BazelConfig
from .provider import BazelProvider

__all__ = ["BazelConfig", "BazelProvider"]
