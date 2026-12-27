"""AnvilGit `gpg_sigstore` provider integration bundle."""

from .config_schema import GpgSigstoreConfig
from .provider import GpgSigstoreProvider

__all__ = ["GpgSigstoreConfig", "GpgSigstoreProvider"]
