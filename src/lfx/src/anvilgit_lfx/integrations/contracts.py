"""Contracts for `anvilgit_lfx.integrations`."""

from __future__ import annotations

from typing import Protocol


class IntegrationsProtocol(Protocol):
    """Protocol implemented by `integrations` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
