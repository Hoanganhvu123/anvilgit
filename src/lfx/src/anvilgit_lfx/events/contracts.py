"""Contracts for `anvilgit_lfx.events`."""

from __future__ import annotations

from typing import Protocol


class EventsProtocol(Protocol):
    """Protocol implemented by `events` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
