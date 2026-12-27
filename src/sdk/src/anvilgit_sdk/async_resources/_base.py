"""Shared base class for AnvilGit async SDK resources."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..pagination import AsyncPaginator, Page, parse_page_dict
from ..transport import AsyncTransport


class AsyncResource:
    """Thin CRUD base for async REST endpoints on AnvilGit."""

    resource_path: str = ""

    def __init__(self, transport: AsyncTransport) -> None:
        self._transport = transport

    def _item_path(self, item_id: str, suffix: str = "") -> str:
        safe = quote(str(item_id).strip(), safe="")
        if not safe:
            raise ValueError("item_id must be non-empty")
        return f"{self.resource_path}/{safe}{suffix}"

    async def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        params: dict[str, Any] | None = None,
    ) -> Page[dict[str, Any]]:
        query = {"page": page, "page_size": page_size, **(params or {})}
        payload = await self._transport.request("GET", self.resource_path, params=query)
        return parse_page_dict(payload, page=page, page_size=page_size)

    def iter_all(self, *, page_size: int = 50) -> AsyncPaginator[dict[str, Any]]:
        async def _fetch(page: int, size: int) -> Page[dict[str, Any]]:
            return await self.list(page=page, page_size=size)

        return AsyncPaginator(_fetch, page_size=page_size)

    async def get(self, item_id: str) -> Any:
        return await self._transport.request("GET", self._item_path(item_id))

    async def create(self, payload: dict[str, Any], *, idempotency_key: str | None = None) -> Any:
        return await self._transport.request(
            "POST",
            self.resource_path,
            json_body=payload,
            idempotency_key=idempotency_key,
        )

    async def update(self, item_id: str, payload: dict[str, Any]) -> Any:
        return await self._transport.request("PATCH", self._item_path(item_id), json_body=payload)

    async def delete(self, item_id: str) -> Any:
        return await self._transport.request("DELETE", self._item_path(item_id))
