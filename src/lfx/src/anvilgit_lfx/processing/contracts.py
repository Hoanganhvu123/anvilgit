"""Contracts for `anvilgit_lfx.processing`."""

from __future__ import annotations

from typing import Protocol


class ProcessingProtocol(Protocol):
    """Protocol implemented by `processing` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
