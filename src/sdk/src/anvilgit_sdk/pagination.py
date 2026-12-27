"""Offset and cursor pagination helpers for the AnvilGit SDK."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")


@dataclass(slots=True)
class Page(Generic[T]):
    """Offset-paginated list response."""

    items: list[T] = field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 50

    @property
    def has_next(self) -> bool:
        return (self.page * self.page_size) < self.total


@dataclass(slots=True)
class CursorPage(Generic[T]):
    """Cursor-paginated list response."""

    items: list[T] = field(default_factory=list)
    next_cursor: str | None = None
    has_more: bool = False


class SyncPaginator(Generic[T]):
    """Iterates across all offset pages synchronously."""

    def __init__(
        self,
        fetcher: Callable[[int, int], Page[T]],
        *,
        page_size: int = 50,
        max_pages: int = 100,
    ) -> None:
        self._fetcher = fetcher
        self._page_size = max(1, page_size)
        self._max_pages = max(1, max_pages)

    def __iter__(self) -> Iterator[T]:
        for page_num in range(1, self._max_pages + 1):
            page = self._fetcher(page_num, self._page_size)
            yield from page.items
            if not page.items or not page.has_next:
                break


class AsyncPaginator(Generic[T]):
    """Iterates across all offset pages asynchronously."""

    def __init__(
        self,
        fetcher: Callable[[int, int], Awaitable[Page[T]]],
        *,
        page_size: int = 50,
        max_pages: int = 100,
    ) -> None:
        self._fetcher = fetcher
        self._page_size = max(1, page_size)
        self._max_pages = max(1, max_pages)

    async def __aiter__(self) -> AsyncIterator[T]:
        for page_num in range(1, self._max_pages + 1):
            page = await self._fetcher(page_num, self._page_size)
            for item in page.items:
                yield item
            if not page.items or not page.has_next:
                break


def parse_page_dict(payload: Any, *, page: int = 1, page_size: int = 50) -> Page[dict[str, Any]]:
    """Coerce standard list/envelope JSON responses into a Page."""
    if isinstance(payload, list):
        rows = [row for row in payload if isinstance(row, dict)]
        return Page(items=rows, total=len(rows), page=1, page_size=max(1, len(rows)))
    if isinstance(payload, dict):
        raw_items = payload.get("items") or payload.get("data") or []
        rows = [row for row in raw_items if isinstance(row, dict)]
        total = int(payload.get("total", len(rows)))
        return Page(
            items=rows,
            total=total,
            page=int(payload.get("page", page)),
            page_size=int(payload.get("page_size", page_size)),
        )
    return Page(items=[], total=0, page=page, page_size=page_size)
