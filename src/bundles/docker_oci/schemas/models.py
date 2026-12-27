"""Data models for Docker OCI bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DockerOciEventEnvelope:
    """Normalized event envelope emitted by `docker_oci`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class DockerOciSyncResult:
    """Summary returned after a Docker OCI sync operation."""

    bundle: str = "docker_oci"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
