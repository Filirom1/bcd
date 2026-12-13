"""Opt-in live regression checks for the migrated French SRU providers."""

import os

import pytest

from src.bcd_api.services.external.catalog.providers.bnf.sru import AsyncBNFClient
from src.bcd_api.services.external.catalog.providers.sudoc.sru import AsyncSudocClient

_LIVE_TESTS_ENABLED = os.getenv("BCD_RUN_EXTERNAL_SRU_TESTS") == "1"
pytestmark = [
    pytest.mark.external,
    pytest.mark.skipif(
        not _LIVE_TESTS_ENABLED,
        reason="set BCD_RUN_EXTERNAL_SRU_TESTS=1 to contact public SRU servers",
    ),
]


@pytest.mark.asyncio
async def test_bnf_live_explain_search_and_unimarc_mapping():
    async with AsyncBNFClient(timeout=20, max_attempts=1) as client:
        explain = await client.explain()
        assert explain is not None
        assert explain.indexes
        assert explain.schemas
        assert explain.supports_index("bib.title")

        records = await client.search_by_text("Harry Potter", limit=5)

    assert records
    assert any("harry potter" in record.get("title", "").casefold() for record in records)
    assert all(record.get("catalog_protocol") == "sru" for record in records)


@pytest.mark.asyncio
async def test_sudoc_live_explain_search_and_pica_mapping():
    async with AsyncSudocClient(timeout=20, max_attempts=1) as client:
        explain = await client.explain()
        assert explain is not None
        assert explain.indexes
        assert explain.schemas

        records = await client.search_by_text("Harry Potter", limit=5)

    assert records
    assert any("harry potter" in record.get("title", "").casefold() for record in records)
    assert all(record.get("source_name") == "sudoc" for record in records)
