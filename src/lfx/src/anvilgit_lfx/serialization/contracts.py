"""Contracts for `anvilgit_lfx.serialization`."""

from __future__ import annotations

from typing import Protocol


class SerializationProtocol(Protocol):
    """Protocol implemented by `serialization` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
