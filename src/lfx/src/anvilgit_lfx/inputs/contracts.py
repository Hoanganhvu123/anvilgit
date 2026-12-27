"""Contracts for `anvilgit_lfx.inputs`."""

from __future__ import annotations

from typing import Protocol


class InputsProtocol(Protocol):
    """Protocol implemented by `inputs` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
