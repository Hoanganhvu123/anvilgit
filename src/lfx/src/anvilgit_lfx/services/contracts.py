"""Contracts for `anvilgit_lfx.services`."""

from __future__ import annotations

from typing import Protocol


class ServicesProtocol(Protocol):
    """Protocol implemented by `services` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
