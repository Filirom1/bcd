from urllib.parse import parse_qs

import httpx
import pytest
from async_sparql import (
    BNF_PROFILE,
    BNF_TARGET,
    WIKIDATA_PROFILE,
    WIKIDATA_TARGET,
    AsyncSparqlClient,
)
from async_sparql import SparqlResponseError, SparqlTransportError
from async_sparql.profile import (
    SparqlLabelResolver,
    SparqlProfile,
    SparqlQueryProfile,
    sparql_string_literal,
)


def test_wikidata_profile_adds_aggregated_result_fields_once_for_combined_search():
    candidate_query = WIKIDATA_PROFILE.build_search_query(
        {"title": "Harry Potter", "author": "Rowling"}, limit=5, language="fr"
    )
    query = WIKIDATA_PROFILE.build_enrichment_query(
        ["http://www.wikidata.org/entity/Q8337"], language="fr"
    )

    assert query.count("?item wdt:P123 ?publisher_item") == 1
    assert query.count("?item wdt:P50 ?author_item") == 1
    assert query.count("SELECT ?item") >= 9
    assert query.count("GROUP BY ?item") >= 9
    assert query.count("VALUES ?item { <http://www.wikidata.org/entity/Q8337> }") >= 10
    assert "?item wdt:P18 ?cover_image" in query
    assert "AS ?cover_url" in query
    assert 'LANGMATCHES(LANG(?title_value), "fr")' in query
    assert "MAX(?title_value) AS ?title" in query
    assert "?author_label" in query
    assert "?keyword_label" in query
    assert "?authors" in query
    assert "?keywords" in query
    assert 'MAX(IF(LANGMATCHES(LANG(?author_name), "fr"), STR(?author_name), ""))' in query
    assert "SAMPLE(STR(?author_name)) AS ?author_fallback" in query
    assert 'MAX(IF(LANGMATCHES(LANG(?keyword_name), "fr"), STR(?keyword_name), ""))' in query
    assert "SAMPLE(STR(?keyword_name)) AS ?keyword_fallback" in query
    assert "CONTAINS" not in query
    assert "SELECT DISTINCT ?item WHERE" in candidate_query
    assert "GROUP_CONCAT" not in candidate_query
    assert "CONTAINS" not in candidate_query
    assert "(MAX(STR(?description_value)) AS ?description)" in query
    assert "GROUP BY ?item ?title" not in query


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value", "pattern"),
    [
        ("title", "Le petit prince", "dcterms:title"),
        ("issn", "1246-5844", 'bibo:issn "1246-5844"'),
    ],
)
async def test_bnf_profile_search_uses_bnf_default_graph(field, value, pattern):
    async def handler(request):
        parameters = parse_qs(request.content.decode())
        assert parameters["default-graph-uri"] == ["http://data.bnf.fr"]
        query = parameters["query"][0]
        assert pattern in query
        return httpx.Response(
            200,
            json={
                "head": {"vars": ["item"]},
                "results": {
                    "bindings": [
                        {
                            "item": {
                                "type": "uri",
                                "value": "https://data.bnf.fr/ark:/12148/cb41023439w#about",
                            }
                        }
                    ]
                },
            },
            request=request,
        )

    async with AsyncSparqlClient(
        target=BNF_TARGET,
        profile=BNF_PROFILE,
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.search(field, value, limit=5)

    assert result.bindings[0]["item"].value.endswith("cb41023439w#about")


def test_wikidata_text_patterns_use_the_configured_language():
    title_query = WIKIDATA_PROFILE.build_search_query(
        "title", "Harry Potter", limit=5, language="en"
    )
    author_query = WIKIDATA_PROFILE.build_search_query(
        "author", "Rowling", limit=5, language="de-AT"
    )

    assert "SERVICE wikibase:mwapi" in title_query
    assert 'mwapi:search "Harry Potter"' in title_query
    assert 'mwapi:language "en"' in title_query
    assert 'wikibase:limit "50"' in title_query
    assert "wd:Q571" in title_query
    assert "wd:Q7725634" in title_query
    assert "wd:Q3331189" in title_query
    assert "@fr" not in title_query
    assert "CONTAINS" not in title_query
    assert 'mwapi:language "de-at"' in author_query
    assert "wd:Q571" in author_query
    assert "CONTAINS" not in author_query
    assert WIKIDATA_TARGET.method == "POST"
    resolver = SparqlLabelResolver(
        identifiers_variable="author_items",
        output_variable="authors",
        where_pattern="VALUES ?entity { {uris} } ?entity rdfs:label ?label .",
    )
    profile = SparqlProfile(
        "test",
        SparqlQueryProfile(
            prefixes={"rdfs": "http://www.w3.org/2000/01/rdf-schema#"},
            label_resolvers=(resolver,),
        ),
    )
    label_query = profile.build_label_resolution_query(
        resolver,
        ["http://www.wikidata.org/entity/Q34660"],
        language="de-AT",
    )
    assert 'LANGMATCHES(LANG(?label), "de-at")' in label_query
    assert "(SAMPLE(STR(?label)) AS ?fallback)" in label_query
    assert '"fr"' not in label_query
    assert '"en"' not in label_query


def test_wikidata_profile_requires_a_language_setting():
    with pytest.raises(ValueError, match="require a valid language tag"):
        WIKIDATA_PROFILE.build_search_query("title", "Harry Potter", limit=5)


def test_bnf_select_does_not_project_unbound_search_variables():
    query = BNF_PROFILE.build_search_query("any", "Foufours", limit=5)
    selected = query.split(" WHERE", 1)[0]

    assert "?title_en" not in selected
    assert "?label" not in selected
    assert "?match" not in selected
    assert "bif:contains \"'Foufours'\"" in query
    assert "(MAX(STR(?description_value)) AS ?description)" in query


def test_bnf_virtuoso_full_text_encodes_each_word_as_a_boolean_term():
    query = BNF_PROFILE.build_search_query("any", "Harry Potter", limit=5)

    assert query.count("bif:contains \"'Harry' AND 'Potter'\"") == 2


def test_sparql_string_literal_escapes_user_input():
    assert sparql_string_literal('Title "quoted"\\line\nnext') == (
        '"Title \\"quoted\\"\\\\line\\nnext"'
    )


@pytest.mark.asyncio
async def test_sparql_ask_and_basic_auth_are_supported():
    async def handler(request):
        assert request.headers["Authorization"] == "Basic dXNlcjpwYXNz"
        return httpx.Response(200, json={"boolean": True}, request=request)

    from async_sparql import SparqlProfile, SparqlTargetConfig

    async with AsyncSparqlClient(
        target=SparqlTargetConfig("https://example.org/sparql", auth=("user", "pass")),
        profile=SparqlProfile("test"),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert await client.ask("ASK { ?item ?predicate ?value }") is True


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 408, 429, 500, 503])
async def test_sparql_response_error_preserves_http_status(status_code):
    async def handler(request):
        return httpx.Response(status_code, text="endpoint error", request=request)

    from async_sparql import SparqlProfile, SparqlTargetConfig

    async with AsyncSparqlClient(
        target=SparqlTargetConfig("https://example.org/sparql"),
        profile=SparqlProfile("test"),
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(SparqlResponseError) as captured:
            await client.select("SELECT * WHERE { ?item ?predicate ?value }")

    assert captured.value.status_code == status_code


@pytest.mark.asyncio
async def test_sparql_client_retries_server_errors_but_not_bad_requests():
    requests = []

    async def handler(request):
        requests.append(request)
        status = 500 if len(requests) == 1 else 200
        return httpx.Response(
            status,
            json={"head": {"vars": []}, "results": {"bindings": []}} if status == 200 else None,
            request=request,
        )

    from async_sparql import SparqlProfile, SparqlTargetConfig

    async with AsyncSparqlClient(
        target=SparqlTargetConfig("https://example.org/sparql"),
        profile=SparqlProfile("test"),
        max_attempts=2,
        retry_base_delay=0,
        retry_max_delay=0,
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.select("SELECT * WHERE { ?item ?predicate ?value }")

    assert len(requests) == 2


@pytest.mark.asyncio
async def test_sparql_client_does_not_retry_bad_request():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(400, text="malformed query", request=request)

    from async_sparql import SparqlProfile, SparqlTargetConfig

    async with AsyncSparqlClient(
        target=SparqlTargetConfig("https://example.org/sparql"),
        profile=SparqlProfile("test"),
        max_attempts=3,
        retry_base_delay=0,
        retry_max_delay=0,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(SparqlResponseError):
            await client.select("SELECT * WHERE { ?item ?predicate ?value }")

    assert len(requests) == 1


@pytest.mark.asyncio
async def test_sparql_client_honors_retry_after_header():
    requests = []
    delays = []

    async def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "0.25"}, request=request)
        return httpx.Response(
            200,
            json={"head": {"vars": []}, "results": {"bindings": []}},
            request=request,
        )

    async def record_delay(delay):
        delays.append(delay)

    from async_sparql import SparqlProfile, SparqlTargetConfig

    async with AsyncSparqlClient(
        target=SparqlTargetConfig("https://example.org/sparql"),
        profile=SparqlProfile("test"),
        max_attempts=2,
        transport=httpx.MockTransport(handler),
        sleep=record_delay,
    ) as client:
        await client.select("SELECT * WHERE { ?item ?predicate ?value }")

    assert len(requests) == 2
    assert delays == [0.25]


@pytest.mark.asyncio
async def test_sparql_transport_failure_has_protocol_specific_error():
    async def handler(request):
        raise httpx.ConnectError("unreachable", request=request)

    from async_sparql import SparqlProfile, SparqlTargetConfig

    async with AsyncSparqlClient(
        target=SparqlTargetConfig("https://example.org/sparql"),
        profile=SparqlProfile("test"),
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(SparqlTransportError):
            await client.select("SELECT * WHERE { ?item ?predicate ?value }")


def test_catalog_failover_retries_only_retryable_sparql_failures():
    import httpx

    from async_sparql import SparqlResponseError, SparqlTransportError
    from src.bcd_api.services.external.catalog.registry import _is_retryable_endpoint_error

    assert not _is_retryable_endpoint_error(SparqlResponseError("bad query", status_code=400))
    assert _is_retryable_endpoint_error(SparqlResponseError("busy", status_code=429))
    assert _is_retryable_endpoint_error(SparqlResponseError("unavailable", status_code=503))
    assert not _is_retryable_endpoint_error(SparqlResponseError("invalid JSON"))
    assert _is_retryable_endpoint_error(SparqlTransportError("endpoint unavailable"))
    assert not _is_retryable_endpoint_error(
        httpx.ConnectError(
            "SRU transport failure", request=httpx.Request("GET", "https://example.org")
        )
    )


@pytest.mark.asyncio
async def test_bnf_profile_combines_title_and_author_on_the_manifestation():
    async def handler(request):
        parameters = parse_qs(request.content.decode())
        assert parameters["default-graph-uri"] == ["http://data.bnf.fr"]
        query = parameters["query"][0]
        assert "dcterms:title" in query
        assert "rdarelationships:expressionManifested" in query
        assert "?expression marcrel:aut ?person" in query
        return httpx.Response(
            200,
            json={
                "head": {"vars": ["item"]},
                "results": {
                    "bindings": [
                        {
                            "item": {
                                "type": "uri",
                                "value": "https://data.bnf.fr/ark:/12148/cb41023439w#about",
                            }
                        }
                    ]
                },
            },
            request=request,
        )

    async with AsyncSparqlClient(
        target=BNF_TARGET,
        profile=BNF_PROFILE,
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.search_by_fields(
            {"title": "Le petit prince", "author": "Antoine de Saint-Exupéry"},
            limit=5,
        )

    assert result.bindings[0]["item"].value.endswith("cb41023439w#about")
