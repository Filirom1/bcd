from urllib.parse import parse_qs

import httpx
import pytest
from async_sparql import (
    BNF_PROFILE,
    BNF_TARGET,
    WIKIDATA_PROFILE,
    WIKIDATA_TARGET,
)

from src.bcd_api.services.external.catalog.providers.sparql import AsyncSparqlCatalogClient
from src.bcd_api.services.external.catalog.registry import _create_sparql_endpoint_client


@pytest.mark.asyncio
async def test_sparql_catalog_adapter_maps_isbn_search_results():
    seen_queries = []

    async def handler(request):
        payload = parse_qs(request.content.decode())
        seen_queries.append(payload["query"][0])
        return httpx.Response(
            200,
            json={
                "head": {
                    "vars": [
                        "item",
                        "title",
                        "authors",
                        "publisher",
                        "publication_year",
                        "language",
                        "description",
                    ]
                },
                "results": {
                    "bindings": [
                        {
                            "item": {
                                "type": "uri",
                                "value": "https://data.bnf.fr/ark:/12148/cb41023439w#about",
                            },
                            "title": {"type": "literal", "value": "Le Petit Prince"},
                            "authors": {"type": "literal", "value": "Saint-Exupéry, Antoine"},
                            "publisher": {"type": "literal", "value": "Gallimard"},
                            "publication_year": {"type": "literal", "value": "1943"},
                            "language": {
                                "type": "literal",
                                "value": "fre",
                            },
                            "description": {
                                "type": "literal",
                                "value": "Non paginé [24] p.",
                            },
                        }
                    ]
                },
            },
            request=request,
        )

    client = AsyncSparqlCatalogClient(
        source="bnf",
        target=BNF_TARGET,
        profile=BNF_PROFILE,
        control_identifier_field="ark",
        control_identifier_pattern=r"ark:/12148/cb\d{8}[0-9a-z]",
        identifier_medium_types={"isbn": "Livre", "issn": "Périodique"},
        transport=httpx.MockTransport(handler),
    )
    async with client:
        record = await client.search_by_isbn("9782070612758")

    assert record["title"] == "Le Petit Prince"
    assert record["isbn"] == "9782070612758"
    assert record["catalog_protocol"] == "sparql"
    assert record["source_name"] == "bnf"
    assert record["authors"] == ["Saint-Exupéry, Antoine"]
    assert record["publisher"] == "Gallimard"
    assert record["publication_year"] == 1943
    assert record["language"] == "fr"
    assert record["description"] == "Non paginé [24] p."
    assert record["page_count"] == 24
    assert record["medium_type"] == "Livre"
    assert "?item dcterms:title ?title_value" in seen_queries[0]
    assert "foaf:familyName ?author_family" in seen_queries[0]
    assert "GROUP BY ?item" in seen_queries[0]


@pytest.mark.asyncio
async def test_wikidata_isbn_search_matches_hyphenated_isbn_and_english_label():
    seen_queries = []

    async def handler(request):
        query = (
            request.url.params["query"]
            if request.method == "GET"
            else parse_qs(request.content.decode())["query"][0]
        )
        seen_queries.append(query)
        if "SELECT DISTINCT ?item WHERE" in query:
            return httpx.Response(
                200,
                json={
                    "head": {"vars": ["item"]},
                    "results": {
                        "bindings": [
                            {
                                "item": {
                                    "type": "uri",
                                    "value": "http://www.wikidata.org/entity/Q63565749",
                                }
                            }
                        ]
                    },
                },
                request=request,
            )
        return httpx.Response(
            200,
            json={
                "head": {
                    "vars": [
                        "item",
                        "isbns",
                        "title",
                        "authors",
                        "publisher",
                        "publication_year",
                        "page_count",
                        "language",
                        "keywords",
                        "description",
                        "cover_url",
                    ]
                },
                "results": {
                    "bindings": [
                        {
                            "item": {
                                "type": "uri",
                                "value": "http://www.wikidata.org/entity/Q63565749",
                            },
                            "isbns": {"type": "literal", "value": "978-0-14-143951-8"},
                            "title": {
                                "type": "literal",
                                "value": "Pride and Prejudice",
                                "xml:lang": "en",
                            },
                            "authors": {
                                "type": "literal",
                                "value": "Jane Austen || Fallback Author",
                            },
                            "publisher": {"type": "literal", "value": "Penguin Classics"},
                            "publication_year": {"type": "literal", "value": "1813"},
                            "page_count": {"type": "literal", "value": "432"},
                            "language": {"type": "literal", "value": "en"},
                            "keywords": {
                                "type": "literal",
                                "value": "Novel || Social classes",
                            },
                            "description": {
                                "type": "literal",
                                "value": "2014 edition of the novel",
                            },
                            "cover_url": {
                                "type": "literal",
                                "value": "https://commons.wikimedia.org/wiki/Special:FilePath/Book_cover.jpg",
                            },
                        }
                    ]
                },
            },
            request=request,
        )

    client = AsyncSparqlCatalogClient(
        source="wikidata",
        target=WIKIDATA_TARGET,
        profile=WIKIDATA_PROFILE,
        language="en",
        identifier_medium_types={"isbn": "Livre", "issn": "Périodique"},
        transport=httpx.MockTransport(handler),
    )
    async with client:
        record = await client.search_by_isbn("9780141439518")

    assert record["title"] == "Pride and Prejudice"
    assert record["title_language"] == "en"
    assert record["isbn"] == "9780141439518"
    assert record["authors"] == ["Jane Austen", "Fallback Author"]
    assert record["publisher"] == "Penguin Classics"
    assert record["publication_year"] == 1813
    assert record["page_count"] == 432
    assert record["language"] == "en"
    assert record["keywords"] == ["Novel", "Social classes"]
    assert record["description"] == "2014 edition of the novel"
    assert (
        record["cover_url"] == "https://commons.wikimedia.org/wiki/Special:FilePath/Book_cover.jpg"
    )
    assert record["medium_type"] == "Livre"
    assert 'VALUES ?isbn_search { "9780141439518"' in seen_queries[0]
    assert '"978-0-14-143951-8"' in seen_queries[0]
    assert (
        "{ { ?item wdt:P212 ?isbn_search . } UNION { ?item wdt:P957 ?isbn_search . } }"
        in seen_queries[0]
    )
    assert "SELECT DISTINCT ?item WHERE" in seen_queries[0]
    assert 'LANGMATCHES(LANG(?description_value), "en")' in seen_queries[1]
    assert 'GROUP_CONCAT(DISTINCT ?keyword_label; SEPARATOR=" || ")' in seen_queries[1]
    assert 'GROUP_CONCAT(DISTINCT ?author_label; SEPARATOR=" || ")' in seen_queries[1]
    assert (
        'MAX(IF(LANGMATCHES(LANG(?author_name), "en"), STR(?author_name), ""))' in seen_queries[1]
    )
    assert "SAMPLE(STR(?author_name)) AS ?author_fallback" in seen_queries[1]
    assert "GROUP BY ?item" in seen_queries[1]
    assert len(seen_queries) == 2


@pytest.mark.asyncio
async def test_sparql_adapter_merges_isbn_10_and_13_from_multiple_bindings():
    async def handler(request):
        return httpx.Response(
            200,
            json={
                "head": {"vars": ["item", "title", "isbn"]},
                "results": {
                    "bindings": [
                        {
                            "item": {"type": "uri", "value": "https://example.org/item"},
                            "title": {"type": "literal", "value": "A title"},
                            "isbn": {"type": "literal", "value": "2-211-05928-7"},
                        },
                        {
                            "item": {"type": "uri", "value": "https://example.org/item"},
                            "title": {"type": "literal", "value": "A title"},
                            "isbn": {"type": "literal", "value": "9782211059282"},
                        },
                    ]
                },
            },
            request=request,
        )

    client = AsyncSparqlCatalogClient(
        source="test",
        target=WIKIDATA_TARGET,
        profile=WIKIDATA_PROFILE,
        language="en",
        transport=httpx.MockTransport(handler),
    )
    async with client:
        records = await client.search_by_text("A title", limit=5)

    assert len(records) == 1
    assert records[0]["isbns"] == ["2211059287", "9782211059282"]
    assert records[0]["isbn"] == "9782211059282"


def test_registered_sparql_endpoint_passes_provider_metadata_and_authentication():
    client = _create_sparql_endpoint_client(
        "bnf",
        {
            "url": "https://data.bnf.fr/sparql",
            "username": "reader",
            "password": "secret",
        },
    )

    assert client._sparql.target.auth == ("reader", "secret")
    assert client._sparql.target.method == "POST"
    assert client.control_identifier_field == "ark"
    assert client.control_identifier_pattern.search("ark:/12148/cb12345678a")
    assert client.identifier_medium_types == {"isbn": "Livre", "issn": "Périodique"}
