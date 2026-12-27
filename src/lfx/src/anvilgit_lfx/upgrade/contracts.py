"""Contracts for `anvilgit_lfx.upgrade`."""

from __future__ import annotations

from typing import Protocol


class UpgradeProtocol(Protocol):
    """Protocol implemented by `upgrade` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
