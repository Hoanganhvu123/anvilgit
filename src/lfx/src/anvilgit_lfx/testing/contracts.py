"""Contracts for `anvilgit_lfx.testing`."""

from __future__ import annotations

from typing import Protocol


class TestingProtocol(Protocol):
    """Protocol implemented by `testing` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
