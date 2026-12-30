"""Google Books and BnF expose cover lookup via their existing notice clients."""

from unittest.mock import AsyncMock

import pytest

from src.bcd_api.services.external.catalog.providers.bnf.sru import AsyncBNFClient
from src.bcd_api.services.external.catalog.providers.google_books import AsyncGoogleBooksClient


@pytest.mark.asyncio
async def test_google_books_cover_interface_reuses_notice_lookup(monkeypatch):
    client = AsyncGoogleBooksClient()
    search = AsyncMock(
        return_value={"title": "Wapiti", "cover_url": "https://books.google.com/cover.jpg"}
    )
    monkeypatch.setattr(client, "search_by_isbn", search)

    result = await client.find_covers("9782070612758", timeout=4)

    assert result == ["https://books.google.com/cover.jpg"]
    search.assert_awaited_once_with("9782070612758", timeout=4)


@pytest.mark.asyncio
async def test_bnf_cover_interface_reuses_notice_lookup(monkeypatch):
    client = AsyncBNFClient()
    search = AsyncMock(return_value={"title": "Wapiti", "ark": "ark:/12148/cb123"})
    monkeypatch.setattr(client, "search_by_isbn", search)
    cover = AsyncMock(return_value="https://openapi.bnf.fr/cover")
    monkeypatch.setattr(client._cover_lookup, "find_cover_by_ark", cover)

    result = await client.find_covers("9782070612758", timeout=3)

    assert result == ["https://openapi.bnf.fr/cover"]
    search.assert_awaited_once_with("9782070612758", timeout=3)
    cover.assert_awaited_once_with("ark:/12148/cb123", timeout=3)
