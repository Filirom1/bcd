"""Standalone public API tests for the reusable MARC 21 mapper/profile."""

import asyncio

import pytest
from async_z3950 import (
    AND,
    MARC21_PROFILE,
    OR,
    AsyncZ3950CatalogClient,
    AsyncZ3950Client,
    BooleanQuery,
    SearchTerm,
    Z3950Error,
    Z3950Profile,
    Z3950RecordProfile,
    Z3950TargetConfig,
)
from marc_fixtures import make_iso2709_record
from marc_records import (
    MARC21_RECORD_SYNTAX_OID,
    MARC21RecordError,
    map_marc21_bibliographic_record,
    parse_iso2709_record,
    parse_marc21_iso2709,
)


def test_marc21_format_syntax_and_default_profile_are_public_and_reusable():
    assert MARC21_RECORD_SYNTAX_OID == "1.2.840.10003.5.10"
    assert MARC21_PROFILE.record.syntax_oid == MARC21_RECORD_SYNTAX_OID
    assert MARC21_PROFILE.record.parser is parse_marc21_iso2709
    assert MARC21_PROFILE.query.index_attributes["title"] == ((1, 4), (4, 2))
    assert MARC21_PROFILE.query.index_attributes["isbn"] == ((1, 7),)


@pytest.mark.asyncio
async def test_marc21_profile_drives_the_public_client_and_parses_present_records():
    raw = make_iso2709_record(
        [
            (
                "020",
                "  ",
                [("a", "978-2-07-061275-8"), ("a", "978-2-07-061276-5")],
            ),
            ("100", "1 ", [("a", "Auteur, Alice")]),
            ("245", "10", [("a", "Titre Koha")]),
        ]
    )
    observed = {}

    class FakeConnection:
        def __init__(self, **options):
            observed["options"] = options

        async def search(self, query, **options):
            return [raw]

        async def close(self):
            observed["closed"] = True

    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("koha.example.test", 9998, "biblios"),
        profile=MARC21_PROFILE,
        connection_factory=FakeConnection,
    )
    async with client:
        records = await client.search_by_text("Titre Koha")

    assert records[0]["title"] == "Titre Koha"
    assert records[0]["isbn"] == "9782070612758"
    assert records[0]["isbns"] == ["9782070612758", "9782070612765"]
    assert records[0]["authors"] == ["Auteur, Alice"]
    assert observed["options"]["record_syntax_oid"] == MARC21_RECORD_SYNTAX_OID
    assert observed["closed"] is True


@pytest.mark.asyncio
async def test_composed_profile_query_returns_mapped_and_raw_records():
    raw = make_iso2709_record(
        [
            ("020", "  ", [("a", "9781582348261")]),
            ("100", "1 ", [("a", "Rowling, J. K.")]),
            ("245", "10", [("a", "Harry Potter")]),
        ]
    )
    observed = {"queries": []}

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, query, **_options):
            observed["queries"].append(query)
            return [raw]

        async def close(self):
            pass

    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("koha.example.test", 9998, "biblios"),
        profile=MARC21_PROFILE,
        connection_factory=FakeConnection,
    )
    assert isinstance(client.build_index_query("isbn", "158234826X"), SearchTerm)
    assert isinstance(client.build_index_query("title", "Harry Potter"), SearchTerm)
    query = BooleanQuery(
        OR,
        client.build_index_query("isbn", "158234826X", expand_isbn_forms=True),
        BooleanQuery(
            AND,
            client.build_index_query("title", "Harry Potter", term_mode="and_words"),
            client.build_index_query("author", "Rowling", term_mode="first_word"),
        ),
    )

    async with client:
        mapped = await client.search_by_query(query, limit=5)
        raw_records = await client.search_raw_by_query(query, limit=5)

    assert isinstance(query.left, BooleanQuery)  # ISBN-10/13 equivalent forms
    assert isinstance(query.right, BooleanQuery)
    assert isinstance(query.right.left, BooleanQuery)  # profile splits title words with AND
    assert isinstance(query.right.right, SearchTerm)
    assert mapped[0]["title"] == "Harry Potter"
    assert mapped[0]["isbns"] == ["9781582348261"]
    assert raw_records == [raw]
    assert observed["queries"] == [query, query]


@pytest.mark.asyncio
async def test_client_retries_once_and_uses_its_configured_connection_pool():
    raw = make_iso2709_record([("245", "10", [("a", "Titre partagé")])])
    state = {"connections": 0, "calls": 0, "active": 0, "max_active": 0}

    class FakeConnection:
        def __init__(self, **_options):
            state["connections"] += 1

        async def search(self, _query, **_options):
            state["calls"] += 1
            call_number = state["calls"]
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
            try:
                await asyncio.sleep(0.005)
                if call_number == 1:
                    raise Z3950Error("peer closed", retryable=True)
                return [raw]
            finally:
                state["active"] -= 1

        async def close(self):
            pass

    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("catalog.test", 210, "biblios"),
        profile=MARC21_PROFILE,
        max_concurrency=2,
        retry_base_delay=0,
        retry_max_delay=0,
        connection_factory=FakeConnection,
    )
    async with client:
        records = await asyncio.gather(*(client.search_by_text("Titre") for _ in range(3)))

    assert state["connections"] == 2
    assert state["calls"] == 4
    assert state["max_active"] == 2
    assert all(batch[0]["title"] == "Titre partagé" for batch in records)


@pytest.mark.asyncio
async def test_search_limits_reject_zero_and_values_above_the_configured_maximum():
    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def close(self):
            pass

    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("catalog.test", 210, "biblios"),
        profile=MARC21_PROFILE,
        max_results=3,
        connection_factory=FakeConnection,
    )
    async with client:
        with pytest.raises(ValueError, match="positive integer"):
            await client.search_by_query(SearchTerm("title", ()), limit=0)
        with pytest.raises(ValueError, match="exceeds the configured max_results"):
            await client.search_raw_by_query(SearchTerm("title", ()), limit=4)


@pytest.mark.asyncio
async def test_raw_client_profile_does_not_require_a_normalized_record_parser():
    raw = b"full provider record"

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, _query, **_options):
            return [raw]

        async def close(self):
            pass

    profile = Z3950Profile(
        name="raw-records",
        record=Z3950RecordProfile(syntax_oid=MARC21_RECORD_SYNTAX_OID),
    )
    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("catalog.test", 210, "biblios"),
        profile=profile,
        connection_factory=FakeConnection,
    )
    async with client:
        assert await client.search_raw_by_query(SearchTerm("all records", ())) == [raw]


@pytest.mark.asyncio
async def test_thin_raw_client_returns_records_without_applying_marc_projection():
    raw = make_iso2709_record([("245", "10", [("a", "Titre brut")])])

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, _query, **_options):
            return [raw]

        async def close(self):
            pass

    async with AsyncZ3950Client(
        target=Z3950TargetConfig("catalog.test", 210, "biblios"),
        profile=MARC21_PROFILE,
        connection_factory=FakeConnection,
    ) as client:
        raw_records = await client.search(SearchTerm("titre", ()))

    assert raw_records == [raw]


def test_marc21_iso2709_mapper_normalizes_common_bibliographic_fields():
    raw = make_iso2709_record(
        [
            ("001", "", [("_", "KOHA-1")]),
            (
                "020",
                "  ",
                [
                    ("a", "978-2-07-061275-8 (paperback)"),
                    ("a", "2-07-061275-9 (paperback)"),
                    ("a", "978-1-58234-826-1 (U.S.)"),
                    ("a", "1-58234-826-X (U.S.)"),
                    ("q", "Paperback"),
                ],
            ),
            ("041", "1 ", [("a", "fre"), ("h", "eng")]),
            ("044", "  ", [("a", "fr#")]),
            ("100", "1 ", [("a", "Auteur, Alice,")]),
            (
                "245",
                "10",
                [("a", "Titre principal :"), ("b", "Sous-titre /"), ("c", "par Alice")],
            ),
            ("264", " 1", [("b", "Éditions Exemple,"), ("c", "[2021].")]),
            (
                "300",
                "  ",
                [("a", "256 pages"), ("b", "illustrations (chiefly color)"), ("c", "22 cm.")],
            ),
            ("490", "1 ", [("a", "Collection Exemple ;"), ("v", "12")]),
            ("520", "  ", [("a", "Résumé de la notice.")]),
            ("650", " 0", [("a", "Romans"), ("v", "Ouvrages pour la jeunesse.")]),
            ("082", "04", [("a", "641.5"), ("2", "23")]),
            ("700", "1 ", [("a", "Illustrateur, Bob"), ("4", "ill")]),
            ("700", "1 ", [("a", "Traducteur, Charlie"), ("e", "translator")]),
        ]
    )

    result = parse_marc21_iso2709(
        raw,
        binding_type_parser=lambda value: "paperback" if value.lower() == "paperback" else None,
        illustration_detector=lambda value: "ill" in value.lower(),
    )

    assert result == {
        "isbn": "9782070612758",
        "isbns": ["9782070612758", "9781582348261"],
        "language": "fr",
        "marc_country_code": "FR",
        "title": "Titre principal",
        "subtitle": "Sous-titre",
        "responsibility_statement": "par Alice",
        "publisher": "Éditions Exemple",
        "publication_year": 2021,
        "page_count": 256,
        "has_illustrations": True,
        "dimensions": "22 cm.",
        "physical_size": "256 pages, illustrations (chiefly color), 22 cm.",
        "collection": "Collection Exemple",
        "series_number": "12",
        "description": "Résumé de la notice.",
        "keywords": ["Romans — Ouvrages pour la jeunesse"],
        "dewey_number": "641.5",
        "authors": ["Auteur, Alice"],
        "illustrators": ["Illustrateur, Bob"],
        "binding_statement": "Paperback",
        "binding_type": "paperback",
        "medium_type": "book",
    }


def test_marc21_mapper_reads_fixed_field_values_and_periodical_type():
    raw = bytearray(
        make_iso2709_record(
            [
                ("008", "", [("_", "000000s2020    fr ||||| |||| 00| 0 fre d")]),
                ("022", "  ", [("a", "1163-7706")]),
                ("245", "00", [("a", "Revue exemple")]),
            ]
        )
    )
    raw[7:8] = b"s"

    result = parse_marc21_iso2709(bytes(raw))

    assert result["issn"] == "1163-7706"
    assert result["language"] == "fr"
    assert result["marc_country_code"] == "FR"
    assert result["publication_year"] == 2020
    assert result["medium_type"] == "periodical"


def test_marc21_mapper_does_not_emit_unknown_country_code():
    fixed_008 = " " * 15 + "xx#" + " " * 22
    raw = make_iso2709_record(
        [
            ("008", "", [("_", fixed_008)]),
            ("245", "10", [("a", "Titre")]),
        ]
    )

    result = parse_marc21_iso2709(raw)

    assert "marc_country_code" not in result


def test_marc21_mapper_accepts_an_already_parsed_iso2709_record():
    raw = make_iso2709_record([("245", "10", [("a", "Notice réutilisée")])])

    result = map_marc21_bibliographic_record(parse_iso2709_record(raw))

    assert result["title"] == "Notice réutilisée"
    assert result["medium_type"] == "book"


def test_marc21_iso2709_parser_reports_malformed_records_and_supports_profile_options():
    with pytest.raises(MARC21RecordError, match="ISO 2709"):
        parse_marc21_iso2709(b"not an ISO 2709 record")

    raw = make_iso2709_record([("245", "10", [("a", "Titre")])])
    result = MARC21_PROFILE.record.parser(
        raw,
        encoding=MARC21_PROFILE.record.encoding,
        book_medium_type="Livre",
        default_target_audience="child",
    )
    assert result["medium_type"] == "Livre"
    assert result["target_audience"] == "child"
