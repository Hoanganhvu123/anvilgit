"""Contracts for `anvilgit_lfx.workflow`."""

from __future__ import annotations

from typing import Protocol


class WorkflowProtocol(Protocol):
    """Protocol implemented by `workflow` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
