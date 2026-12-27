"""Contracts for `anvilgit_lfx.config`."""

from __future__ import annotations

from typing import Protocol


class ConfigProtocol(Protocol):
    """Protocol implemented by `config` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
