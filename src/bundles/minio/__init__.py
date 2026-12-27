"""AnvilGit `minio` provider integration bundle."""

from .config_schema import MinioConfig
from .provider import MinioProvider

__all__ = ["MinioConfig", "MinioProvider"]
