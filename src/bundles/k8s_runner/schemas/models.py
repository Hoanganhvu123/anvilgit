"""Data models for Kubernetes Runner bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class K8sRunnerEventEnvelope:
    """Normalized event envelope emitted by `k8s_runner`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class K8sRunnerSyncResult:
    """Summary returned after a Kubernetes Runner sync operation."""

    bundle: str = "k8s_runner"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
