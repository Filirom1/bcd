"""Tests for the Sudoc UNIMARC profile on the shared Z39.50 client."""

import pytest
from async_z3950 import AND, BooleanQuery, SearchTerm, Z3950TargetConfig

from src.bcd_api.services.external.catalog.adapters import BCDSudocZ3950CatalogClient
from src.bcd_api.services.external.catalog.providers.sudoc.z3950 import SUDOC_UNIMARC_PROFILE
from tests.unit.services.marc_fixtures import make_iso2709_record


@pytest.fixture
def sudoc_unimarc_record():
    return make_iso2709_record(
        [
            ("001", "", [("_", "123456789")]),
            ("010", "##", [("a", "9782070612758")]),
            ("101", "0#", [("a", "fre")]),
            ("200", "1#", [("a", "Méditérranée balades")]),
            ("210", "##", [("c", "Gallimard"), ("d", "2020")]),
            ("700", "##", [("a", "Camus"), ("b", "Albert")]),
            ("011", "0#", [("a", "1163-7706")]),
        ]
    )


def test_sudoc_profile_uses_public_unimarc_utf8_bib1_settings():
    assert SUDOC_UNIMARC_PROFILE.name == "sudoc-unimarc"
    assert SUDOC_UNIMARC_PROFILE.record.syntax_oid == "1.2.840.10003.5.1"
    assert SUDOC_UNIMARC_PROFILE.record.encoding == "utf-8"
    assert SUDOC_UNIMARC_PROFILE.query.index_attributes["isbn"] == ((1, 7),)
    assert SUDOC_UNIMARC_PROFILE.query.index_attributes["issn"] == ((1, 8),)
    assert SUDOC_UNIMARC_PROFILE.query.index_attributes["title"] == ((1, 4), (4, 2))
    assert SUDOC_UNIMARC_PROFILE.query.index_attributes["author"] == ((1, 1003), (4, 1))
    parser_options = dict(SUDOC_UNIMARC_PROFILE.record.parser_options)
    text_normalizer = parser_options.pop("text_normalizer")
    assert parser_options == {
        "book_medium_type": "Livre",
        "periodical_medium_type": "Périodique",
        "default_target_audience": "child",
    }
    assert callable(text_normalizer)


@pytest.mark.parametrize(
    ("raw_title", "expected_title"),
    [
        ("\x98L'\x9ce\u0301tranger", "L'étranger"),
        ("\x98Le \x9cPetit Prince", "Le Petit Prince"),
        ("[xc2][x98]Le [xc2][x9c]Petit Prince", "Le Petit Prince"),
    ],
)
def test_sudoc_profile_normalizes_abes_nonfiling_markers(raw_title, expected_title):
    record = make_iso2709_record(
        [
            ("200", "1#", [("a", raw_title)]),
            ("700", "##", [("a", "Saint-Exupe\u0301ry"), ("b", "Antoine de")]),
        ]
    )
    parser = SUDOC_UNIMARC_PROFILE.record.parser
    assert parser is not None

    result = parser(
        record,
        encoding=SUDOC_UNIMARC_PROFILE.record.encoding,
        **SUDOC_UNIMARC_PROFILE.record.parser_options,
    )

    assert result["title"] == expected_title
    assert result["authors"] == ["Saint-Exupéry, Antoine de"]


@pytest.mark.asyncio
async def test_sudoc_profile_builds_a_standard_bib1_title_author_query(sudoc_unimarc_record):
    observed = {}

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, query, **_options):
            observed["query"] = query
            return [sudoc_unimarc_record]

        async def close(self):
            return None

    target = Z3950TargetConfig(host="koha.test", port=9998, database="biblios", rate_limit=0)
    async with BCDSudocZ3950CatalogClient(
        target=target,
        profile=SUDOC_UNIMARC_PROFILE,
        connection_factory=FakeConnection,
    ) as client:
        results = await client.search_by_title_author("Méditérranée balades", "Camus, Albert")

    assert len(results) == 1
    assert results[0]["_score"] == 1.0
    assert observed["query"] == BooleanQuery(
        AND,
        BooleanQuery(
            AND,
            SearchTerm("mediterranee", ((1, 4), (4, 2))),
            SearchTerm("balades", ((1, 4), (4, 2))),
        ),
        SearchTerm("camus", ((1, 1003), (4, 1))),
    )


@pytest.mark.asyncio
async def test_sudoc_client_searches_issn_with_profile_and_returns_normalized_notice(
    sudoc_unimarc_record,
):
    observed = {}

    class FakeConnection:
        def __init__(self, **options):
            observed["connection"] = options

        async def search(self, query, **options):
            observed["query"] = query
            observed["search_options"] = options
            return [sudoc_unimarc_record]

        async def close(self):
            observed["closed"] = True

    target = Z3950TargetConfig(
        host="catalog.example.test",
        port=10646,
        database="abes-z39-public",
        authentication=None,
        rate_limit=0,
    )
    async with BCDSudocZ3950CatalogClient(
        target=target,
        profile=SUDOC_UNIMARC_PROFILE,
        connection_factory=FakeConnection,
    ) as client:
        result = await client.search_by_issn("1163-7706")

    assert result["title"] == "Méditérranée balades"
    assert result["isbn"] == "9782070612758"
    assert result["issn"] == "1163-7706"
    assert result["authors"] == ["Camus, Albert"]
    assert result["medium_type"] == "Périodique"
    assert result["target_audience"] == "child"
    assert result["source_name"] == "sudoc"
    assert result["catalog_protocol"] == "z3950-sudoc"
    assert observed["query"] == SearchTerm("1163-7706", ((1, 8),))
    assert observed["connection"]["authentication"] is None
    assert observed["connection"]["database"] == "abes-z39-public"
    assert observed["connection"]["record_syntax_oid"] == "1.2.840.10003.5.1"
    assert observed["closed"] is True


@pytest.mark.asyncio
async def test_sudoc_client_search_by_text_preserves_title_filter_and_source(
    sudoc_unimarc_record,
):
    observed = {}

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, query, **options):
            observed["query"] = query
            observed["options"] = options
            return [sudoc_unimarc_record]

        async def close(self):
            return None

    target = Z3950TargetConfig(host="koha.test", port=9998, database="biblios", rate_limit=0)
    async with BCDSudocZ3950CatalogClient(
        target=target,
        profile=SUDOC_UNIMARC_PROFILE,
        connection_factory=FakeConnection,
    ) as client:
        results = await client.search_by_text("Méditérranée balades")

    assert len(results) == 1
    assert results[0]["source_name"] == "sudoc"
    assert results[0]["_confidence"] in {"high", "low"}
    assert observed["query"] == BooleanQuery(
        AND,
        SearchTerm("mediterranee", ((1, 4), (4, 2))),
        SearchTerm("balades", ((1, 4), (4, 2))),
    )
    assert observed["options"]["limit"] == 10


@pytest.mark.asyncio
async def test_sudoc_text_search_filters_records_without_a_title_match(sudoc_unimarc_record):
    unrelated_record = make_iso2709_record(
        [
            ("200", "1#", [("a", "The faces of Torah")]),
            ("700", "##", [("a", "Author")]),
        ]
    )

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, _query, **_options):
            return [unrelated_record, sudoc_unimarc_record]

        async def close(self):
            return None

    target = Z3950TargetConfig(host="koha.test", port=9998, database="biblios", rate_limit=0)
    async with BCDSudocZ3950CatalogClient(
        target=target,
        profile=SUDOC_UNIMARC_PROFILE,
        connection_factory=FakeConnection,
    ) as client:
        results = await client.search_by_text("Méditérranée balades")

    assert [record["title"] for record in results] == ["Méditérranée balades"]
    assert results[0]["_confidence"] == "high"
