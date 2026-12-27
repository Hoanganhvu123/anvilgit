"""AnvilGit `tailscale` provider integration bundle."""

from .config_schema import TailscaleConfig
from .provider import TailscaleProvider

__all__ = ["TailscaleConfig", "TailscaleProvider"]
