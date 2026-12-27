"""Abstract contract for git_storage service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import GitStorageSnapshot, GitStorageState


class GitStorageBase(ABC):
    """Protocol base class for AnvilGit git_storage (vcs)."""

    name: str = "git_storage"
    layer: str = "vcs"

    @abstractmethod
    def current_state(self) -> GitStorageState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> GitStorageSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
