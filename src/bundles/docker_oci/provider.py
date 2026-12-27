"""Typed provider runtime for the AnvilGit Docker OCI bundle."""

from __future__ import annotations

from urllib.parse import urlparse

from .config_schema import DockerOciConfig

BUNDLE_ID = "docker_oci"
CATEGORY = "registry"
PROTOCOLS: tuple[str, ...] = ("https", "oci")
SUPPORTED_EVENTS: tuple[str, ...] = ("manifest.pushed", "manifest.deleted")


class DockerOciProvider:
    """Integration provider connecting AnvilGit with Docker OCI."""

    bundle_id: str = BUNDLE_ID
    category: str = CATEGORY
    protocols: tuple[str, ...] = PROTOCOLS
    supported_events: tuple[str, ...] = SUPPORTED_EVENTS

    def __init__(self, config: DockerOciConfig | None = None) -> None:
        self.config = config or DockerOciConfig()
        self.config.validate()

    def describe(self) -> dict[str, object]:
        return {
            "id": self.bundle_id,
            "name": "Docker OCI",
            "category": self.category,
            "protocols": list(self.protocols),
            "events": list(self.supported_events),
            "config": self.config.redacted_dict(),
        }

    def build_url(self, path: str) -> str:
        base = self.config.endpoint.rstrip("/")
        suffix = path.lstrip("/")
        if ".." in suffix or "\r" in suffix or "\n" in suffix:
            raise ValueError(f"Unsafe path segment for docker_oci: {path!r}")
        return f"{base}/{suffix}" if suffix else base

    def probe_ready(self) -> dict[str, object]:
        parsed = urlparse(self.config.endpoint)
        return {
            "bundle": self.bundle_id,
            "enabled": self.config.enabled,
            "scheme": parsed.scheme,
            "ready": bool(parsed.scheme) and self.config.enabled,
        }
