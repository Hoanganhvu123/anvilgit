"""Consistent offset/limit pagination helpers for SQLAlchemy queries and sequences."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

T = TypeVar("T")

MAX_PAGE_LIMIT = 200
DEFAULT_PAGE_LIMIT = 50


@dataclass(frozen=True)
class PageParams:
    """Bounded pagination request parameters."""

    limit: int = DEFAULT_PAGE_LIMIT
    offset: int = 0

    def __post_init__(self) -> None:
        if self.limit < 1:
            object.__setattr__(self, "limit", 1)
        elif self.limit > MAX_PAGE_LIMIT:
            object.__setattr__(self, "limit", MAX_PAGE_LIMIT)
        if self.offset < 0:
            object.__setattr__(self, "offset", 0)


@dataclass(frozen=True)
class PaginatedResult(Generic[T]):
    """Envelope representing a paginated slice of results."""

    items: list[T]
    total: int
    limit: int
    offset: int

    @property
    def has_more(self) -> bool:
        return (self.offset + len(self.items)) < self.total

    def to_dict(self, serializer: Any | None = None) -> dict[str, Any]:
        payload_items = [serializer(item) for item in self.items] if serializer else self.items
        return {
            "items": payload_items,
            "total": self.total,
            "limit": self.limit,
            "offset": self.offset,
            "has_more": self.has_more,
        }


def paginate_query(
    db: Session,
    stmt: Select[Any],
    *,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> PaginatedResult[Any]:
    """Execute a SQLAlchemy select with total count and bounded limit/offset."""
    params = PageParams(limit=limit, offset=offset)
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int(db.execute(count_stmt).scalar_one() or 0)
    rows = list(db.execute(stmt.limit(params.limit).offset(params.offset)).scalars().all())
    return PaginatedResult(items=rows, total=total, limit=params.limit, offset=params.offset)


def paginate_sequence(
    items: Sequence[T],
    *,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> PaginatedResult[T]:
    """Slice an in-memory sequence with identical pagination metadata."""
    params = PageParams(limit=limit, offset=offset)
    total = len(items)
    sliced = list(items[params.offset : params.offset + params.limit])
    return PaginatedResult(items=sliced, total=total, limit=params.limit, offset=params.offset)
