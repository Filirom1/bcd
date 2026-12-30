"""Standalone public API tests for profile-driven searches and MARC formats."""

import pytest
from async_z3950 import (
    AsyncZ3950CatalogClient,
    SearchTerm,
    Z3950CatalogPolicy,
    Z3950Profile,
    Z3950QueryProfile,
    Z3950RecordProfile,
    Z3950TargetConfig,
)
from marc_fixtures import make_iso2709_record
from marc_records import (
    INTERMARC_RECORD_SYNTAX_OID,
    UNIMARC_RECORD_SYNTAX_OID,
    INTERMARCRecordError,
    ISO2709Record,
    MARCEncodingError,
    MARCField,
    MARCRecordError,
    MARCSubfields,
    UNIMARCRecordError,
    map_intermarc_authority_record,
    map_intermarc_bibliographic_record,
    map_marc21_bibliographic_record,
    map_unimarc_authority_record,
    map_unimarc_bibliographic_record,
    parse_intermarc_authority_iso2709,
    parse_intermarc_bibliographic_iso2709,
    parse_iso2709_record,
    parse_marc21_iso2709,
    parse_unimarc_authority_iso2709,
    parse_unimarc_iso2709,
    parse_unimarc_record_xml,
)


def test_format_record_syntax_oids_are_public():
    assert UNIMARC_RECORD_SYNTAX_OID == "1.2.840.10003.5.1"
    assert INTERMARC_RECORD_SYNTAX_OID == "1.2.840.10003.5.2"


@pytest.mark.asyncio
async def test_batched_isbn_grouping_checks_all_isbns_in_a_notice():
    first_isbn = "9782070612758"
    requested_isbn = "9782800687346"

    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, _query, **_options):
            return [b"record"]

        async def close(self):
            pass

    profile = Z3950Profile(
        name="multi-isbn",
        record=Z3950RecordProfile(
            syntax_oid=UNIMARC_RECORD_SYNTAX_OID,
            parser=lambda _raw, **_options: {
                "isbn": first_isbn,
                "isbns": [first_isbn, requested_isbn],
            },
        ),
        query=Z3950QueryProfile(index_attributes={"isbn": ((1, 7),)}),
        catalog=Z3950CatalogPolicy(
            isbn_query_batch_limit=4,
            isbn_bulk_batch_size=4,
        ),
    )
    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("catalog.test", 210, "biblios"),
        profile=profile,
        connection_factory=FakeConnection,
    )

    async with client:
        records = [record async for record in client.iter_many([requested_isbn])]

    assert len(records) == 1
    assert records[0]["isbn"] == first_isbn
    assert requested_isbn in records[0]["isbns"]


def test_unimarc_uses_702_function_codes_and_maps_corporate_contributors():
    raw = make_iso2709_record(
        [
            ("200", "1#", [("a", "A catalogue of books")]),
            ("700", "##", [("a", "Lovelace"), ("b", "Ada")]),
            ("702", "##", [("a", "Illustrator"), ("b", "Alice"), ("4", "440")]),
            ("702", "##", [("a", "Translator"), ("b", "Bob"), ("4", "340")]),
            ("710", "##", [("a", "Example University"), ("b", "Department of Books")]),
            (
                "711",
                "##",
                [
                    ("a", "Reading Conference"),
                    ("b", "4th Meeting"),
                    ("c", "Paris"),
                    ("d", "2024"),
                ],
            ),
        ]
    )

    result = parse_unimarc_iso2709(raw)

    assert result["authors"] == [
        "Lovelace, Ada",
        "Example University Department of Books",
        "Reading Conference 4th Meeting Paris 2024",
    ]
    assert result["illustrators"] == ["Illustrator, Alice"]


def test_intermarc_prefers_the_summary_field_over_the_series_note():
    raw = make_iso2709_record(
        [
            ("245", "1 ", [("a", "A title")]),
            ("330", "  ", [("a", "Summary of the document")]),
            ("830", "  ", [("a", "Series statement")]),
        ]
    )

    result = map_intermarc_bibliographic_record(parse_iso2709_record(raw))

    assert result["description"] == "Summary of the document"


@pytest.mark.asyncio
async def test_public_profile_client_queries_a_configured_provider():
    observed = {}

    class FakeConnection:
        def __init__(self, **options):
            observed["connection"] = options

        async def search(self, query, **options):
            observed["query"] = query
            return [b"provider record"]

        async def close(self):
            observed["closed"] = True

    profile = Z3950Profile(
        name="fixture-unimarc",
        record=Z3950RecordProfile(
            syntax_oid="1.2.840.10003.5.1",
            parser=lambda raw, *, encoding, label: {
                "title": raw.decode(encoding),
                "label": label,
            },
            parser_options={"label": "configured-by-profile"},
        ),
        query=Z3950QueryProfile(index_attributes={"title": ((1, 4),)}),
    )
    target = Z3950TargetConfig("catalog.example.test", 210, "catalog", timeout=3)
    client = AsyncZ3950CatalogClient(
        target=target,
        profile=profile,
        connection_factory=FakeConnection,
    )

    async with client:
        records = await client.search_by_text("Example title")

    assert records == [
        {
            "title": "provider record",
            "label": "configured-by-profile",
        }
    ]
    assert observed["query"] == SearchTerm("Example title", ((1, 4),))
    assert observed["connection"]["host"] == "catalog.example.test"
    assert observed["connection"]["record_syntax_oid"] == "1.2.840.10003.5.1"
    assert observed["closed"] is True


@pytest.mark.asyncio
async def test_parser_override_receives_explicit_options_without_result_mutation():
    class FakeConnection:
        def __init__(self, **_options):
            pass

        async def search(self, _query, **_options):
            return [b"record"]

        async def close(self):
            pass

    profile = Z3950Profile(
        name="override-parser",
        record=Z3950RecordProfile(
            syntax_oid=UNIMARC_RECORD_SYNTAX_OID,
            parser=lambda *_args, **_options: {"profile": True},
            parser_options={"mode": "profile"},
        ),
    )
    parsed_options = []

    def override(_raw, *, encoding, mode):
        parsed_options.append((encoding, mode))
        return {"title": "Untouched"}

    client = AsyncZ3950CatalogClient(
        target=Z3950TargetConfig("catalog.test", 210, "biblios"),
        profile=profile,
        connection_factory=FakeConnection,
    )
    async with client:
        records = await client.search_by_query(
            SearchTerm("query", ()),
            record_parser=override,
            parser_options={"mode": "override"},
        )

    assert parsed_options == [("utf-8", "override")]
    assert records == [{"title": "Untouched"}]


def test_iso2709_reader_preserves_subfield_order_control_spaces_and_leader_map():
    leader = bytearray(b"00000nam a2200000   4500")
    leader[20:23] = b"540"
    raw = make_iso2709_record(
        [
            ("008", "", [("_", "   2024    fr  ")]),
            (
                "650",
                " 0",
                [("a", "Sujet"), ("x", "Subdivision"), ("a", "Répété"), ("z", "Lieu")],
            ),
        ],
        leader=leader,
    )

    parsed = parse_iso2709_record(raw)

    assert parsed.fields[0].subfields.get("_") == ["   2024    fr  "]
    assert isinstance(parsed.fields[1].subfields, MARCSubfields)
    assert parsed.fields[1].subfields.entries == (
        ("a", "Sujet"),
        ("x", "Subdivision"),
        ("a", "Répété"),
        ("z", "Lieu"),
    )


def test_iso2709_reader_detects_ambiguous_legacy_encoding_and_supports_explicit_codec():
    raw = make_iso2709_record(
        [("245", "10", [("a", "Été")])],
        encoding="iso-8859-1",
    )

    with pytest.raises(MARCEncodingError, match="leader position 9"):
        parse_iso2709_record(raw)
    assert parse_iso2709_record(raw, encoding="iso-8859-1").fields[0].subfields.get("a") == ["Été"]


def test_iso2709_reader_can_tolerate_trailing_bytes_only_when_configured():
    raw = make_iso2709_record([("245", "10", [("a", "Titre")])])

    with pytest.raises(MARCRecordError, match="declared ISO 2709 length"):
        parse_iso2709_record(raw + b"padding")
    assert parse_iso2709_record(raw + b"padding", strict_length=False).fields[0].subfields.get(
        "a"
    ) == ["Titre"]


def test_public_iso2709_reader_returns_standalone_record_types():
    raw = make_iso2709_record([("001", "", [("_", "PPN123")]), ("200", "1#", [("a", "Titre")])])

    parsed = parse_iso2709_record(raw)

    assert isinstance(parsed, ISO2709Record)
    assert isinstance(parsed.fields[0], MARCField)
    assert parsed.fields[0].subfields.entries == (("_", "PPN123"),)


def test_public_unimarc_mapper_normalizes_bibliographic_fields():
    raw = make_iso2709_record(
        [
            (
                "010",
                "##",
                [("a", "9782070612758"), ("a", "9782070612765"), ("b", "rel.")],
            ),
            ("101", "0#", [("a", "Fre")]),
            ("200", "1#", [("a", "La médiathèque"), ("e", "Collection")]),
            ("210", "##", [("c", "Éditeur"), ("d", "2020")]),
        ]
    )

    result = parse_unimarc_iso2709(raw)

    assert result["isbn"] == "9782070612758"
    assert result["isbns"] == ["9782070612758", "9782070612765"]
    assert result["title"] == "La médiathèque"
    assert result["language"] == "fr"
    assert result["medium_type"] == "book"
    assert "target_audience" not in result


@pytest.mark.parametrize(
    ("parser", "mapper", "fields"),
    [
        (
            parse_marc21_iso2709,
            map_marc21_bibliographic_record,
            [("100", "1 ", [("a", "Smith"), ("b", "Alex")]), ("245", "10", [("a", "Mixed title")])],
        ),
        (
            parse_unimarc_iso2709,
            map_unimarc_bibliographic_record,
            [("200", "1#", [("a", "Mixed title")]), ("700", "##", [("a", "Smith"), ("b", "Alex")])],
        ),
        (
            parse_intermarc_bibliographic_iso2709,
            map_intermarc_bibliographic_record,
            [("100", "  ", [("a", "Smith"), ("m", "Alex")]), ("245", "1 ", [("a", "Mixed title")])],
        ),
    ],
)
def test_marc_bibliographic_parsers_share_provider_text_normalizer(parser, mapper, fields):
    raw = make_iso2709_record(fields)
    parsed = parse_iso2709_record(raw)

    parsed_result = parser(raw, text_normalizer=str.upper)
    mapped_result = mapper(parsed, text_normalizer=str.upper)

    assert parsed_result["title"] == "MIXED TITLE"
    assert parsed_result["authors"] == ["SMITH, ALEX"]
    assert mapped_result["title"] == "MIXED TITLE"
    assert mapped_result["authors"] == ["SMITH, ALEX"]


def test_unimarc_xml_parser_reports_invalid_xml_and_returns_none_for_an_empty_result():
    with pytest.raises(UNIMARCRecordError, match="Malformed UNIMARC XML"):
        parse_unimarc_record_xml(b"<broken")

    assert (
        parse_unimarc_record_xml(
            b'<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">'
            b"<srw:numberOfRecords>0</srw:numberOfRecords></srw:searchRetrieveResponse>"
        )
        is None
    )


def test_unimarc_parser_reports_malformed_records():
    with pytest.raises(UNIMARCRecordError, match="ISO 2709"):
        parse_unimarc_authority_iso2709(b"not a MARC record")


def test_public_intermarc_bibliographic_and_authority_mappers_are_reusable():
    bibliographic_bytes = make_iso2709_record(
        [
            ("245", "10", [("a", "Intermarc title")]),
            ("020", "##", [("a", "9782070612758"), ("a", "9782070612765")]),
            ("100", "1#", [("a", "Auteur"), ("m", "Prénom")]),
        ]
    )
    authority_bytes = make_iso2709_record(
        [
            ("001", "", [("_", "AUTH-1")]),
            ("100", "1#", [("a", "Forme retenue")]),
            ("400", "1#", [("a", "Variante")]),
        ]
    )
    bibliographic = parse_iso2709_record(bibliographic_bytes)
    authority = parse_iso2709_record(authority_bytes)

    mapped_book = map_intermarc_bibliographic_record(bibliographic)
    mapped_authority = map_intermarc_authority_record(authority)

    assert mapped_book["title"] == "Intermarc title"
    assert mapped_book["isbn"] == "9782070612758"
    assert mapped_book["isbns"] == ["9782070612758", "9782070612765"]
    assert mapped_book["authors"] == ["Auteur, Prénom"]
    assert mapped_book["medium_type"] == "book"
    assert mapped_authority["authority_id"] == "AUTH-1"
    assert mapped_authority["label"] == "Forme retenue"
    assert mapped_authority["rejected_forms"] == ["Variante"]
    assert parse_intermarc_bibliographic_iso2709(bibliographic_bytes) == mapped_book
    assert parse_intermarc_authority_iso2709(authority_bytes) == mapped_authority
    with pytest.raises(INTERMARCRecordError):
        parse_intermarc_bibliographic_iso2709(b"not a MARC record")


def test_public_unimarc_authority_mapper_maps_headings_and_variants():
    record = parse_iso2709_record(
        make_iso2709_record(
            [
                ("001", "", [("_", "AUTH-2")]),
                ("200", "1#", [("a", "Nom préféré")]),
                ("400", "1#", [("a", "Nom rejeté")]),
            ]
        )
    )

    result = map_unimarc_authority_record(record)
    from_bytes = parse_unimarc_authority_iso2709(
        make_iso2709_record(
            [
                ("001", "", [("_", "AUTH-2")]),
                ("200", "1#", [("a", "Nom préféré")]),
                ("400", "1#", [("a", "Nom rejeté")]),
            ]
        )
    )

    assert from_bytes == result
    assert result["authority_id"] == "AUTH-2"
    assert result["label"] == "Nom préféré"
    assert result["rejected_forms"] == ["Nom rejeté"]
