"""Contracts for `anvilgit_lfx.schema`."""

from __future__ import annotations

from typing import Protocol


class SchemaProtocol(Protocol):
    """Protocol implemented by `schema` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
