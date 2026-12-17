"""Opt-in live regression checks for BnF and Wikidata SPARQL profiles."""

import os

import httpx
import pytest
from async_sparql import BNF_PROFILE, BNF_TARGET, WIKIDATA_PROFILE, WIKIDATA_TARGET

from src.bcd_api.services.external.catalog.providers.sparql import AsyncSparqlCatalogClient

_LIVE_TESTS_ENABLED = os.getenv("BCD_RUN_EXTERNAL_SPARQL_TESTS") == "1"
pytestmark = [
    pytest.mark.external,
    pytest.mark.skipif(
        not _LIVE_TESTS_ENABLED,
        reason="set BCD_RUN_EXTERNAL_SPARQL_TESTS=1 to contact public SPARQL services",
    ),
]


@pytest.mark.asyncio
async def test_bnf_live_full_text_search_returns_mapped_records():
    async with AsyncSparqlCatalogClient(
        source="bnf",
        target=BNF_TARGET,
        profile=BNF_PROFILE,
        language="fr",
        control_identifier_field="ark",
        control_identifier_pattern=r"ark:/12148/cb\d{8}[0-9a-z]",
        identifier_medium_types={"isbn": "Livre", "issn": "Périodique"},
        max_attempts=1,
        transport=httpx.AsyncHTTPTransport(verify=False),
    ) as client:
        records = await client.search_by_text("Harry Potter", limit=5, timeout=20)

    assert records
    assert any(
        "harry" in record["title"].casefold() and "potter" in record["title"].casefold()
        for record in records
    )
    assert any(record.get("ark", "").startswith("ark:/12148/cb") for record in records)


@pytest.mark.asyncio
async def test_wikidata_live_exact_title_and_author_searches():
    async with AsyncSparqlCatalogClient(
        source="wikidata",
        target=WIKIDATA_TARGET,
        profile=WIKIDATA_PROFILE,
        language="en",
        identifier_medium_types={"isbn": "Livre", "issn": "Périodique"},
        max_attempts=1,
        transport=httpx.AsyncHTTPTransport(verify=False),
    ) as client:
        title_results = await client.search_by_text("The Little Prince", limit=5, timeout=20)
        combined_results = await client.search_by_title_author(
            "The Little Prince", "Saint-Exupéry", limit=5, timeout=20
        )
        isbn_10_results = await client.search_by_isbn("0141439513", timeout=20)
        isbn_13_results = await client.search_by_isbn("9780141439518", timeout=20)
        issn_results = await client.search_by_issn("0028-0836", timeout=20)
        client.set_language("fr")
        french_results = await client.search_by_title_author(
            "Le Petit Prince", "Saint-Exupéry", limit=5, timeout=20
        )

    assert title_results
    assert any(record["title"].casefold() == "the little prince" for record in title_results)
    assert combined_results
    assert isbn_10_results and isbn_10_results["title"].casefold() == "pride and prejudice"
    assert isbn_10_results["isbn"] == "9780141439518"
    assert isbn_13_results and isbn_13_results["title"].casefold() == "pride and prejudice"
    assert isbn_13_results["isbn"] == "9780141439518"
    assert issn_results and issn_results["issn"] == "0028-0836"
    assert french_results
    assert any(record["title"].casefold() == "le petit prince" for record in french_results)
