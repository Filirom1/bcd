"""Standalone public API tests for profile-driven searches and MARC formats."""

from xml.etree import ElementTree as ET

import pytest
from async_z3950 import (
    INTERMARC_RECORD_SYNTAX_OID,
    UNIMARC_RECORD_SYNTAX_OID,
    AsyncZ3950CatalogClient,
    INTERMARCRecordError,
    ISO2709Record,
    MARCEncodingError,
    MARCField,
    MARCRecordError,
    MARCSubfields,
    SearchTerm,
    UNIMARCRecordError,
    Z3950Profile,
    Z3950QueryProfile,
    Z3950RecordProfile,
    Z3950TargetConfig,
    iso2709_to_marcxchange_xml,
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
from marc_fixtures import make_iso2709_record


def test_format_record_syntax_oids_are_public():
    assert UNIMARC_RECORD_SYNTAX_OID == "1.2.840.10003.5.1"
    assert INTERMARC_RECORD_SYNTAX_OID == "1.2.840.10003.5.2"


@pytest.mark.asyncio
async def test_public_profile_client_queries_a_configured_provider_without_bcd():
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
        protocol_label="z3950-fixture",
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
            "catalog_protocol": "z3950-fixture",
        }
    ]
    assert observed["query"] == SearchTerm("Example title", ((1, 4),))
    assert observed["connection"]["host"] == "catalog.example.test"
    assert observed["connection"]["record_syntax_oid"] == "1.2.840.10003.5.1"
    assert observed["closed"] is True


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


def test_unimarc_iso2709_to_marcxchange_is_available_without_parsing_back_for_fields():
    raw = make_iso2709_record(
        [
            ("001", "", [("_", "PPN-1")]),
            ("200", "1#", [("a", "Titre MarcXchange")]),
        ]
    )

    xml = iso2709_to_marcxchange_xml(raw)
    root = ET.fromstring(xml)

    assert root.findtext(".//{http://www.loc.gov/zing/srw/}numberOfRecords") == "1"
    assert (
        root.findtext(
            './/{info:lc/xmlns/marcxchange-v2}datafield[@tag="200"]/'
            '{info:lc/xmlns/marcxchange-v2}subfield[@code="a"]'
        )
        == "Titre MarcXchange"
    )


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


def test_unimarc_iso2709_converter_reports_malformed_records_and_indicators():
    with pytest.raises(UNIMARCRecordError, match="ISO 2709"):
        iso2709_to_marcxchange_xml(b"not a MARC record")

    record_without_indicators = make_iso2709_record([("200", "", [])])
    with pytest.raises(UNIMARCRecordError, match="indicators"):
        iso2709_to_marcxchange_xml(record_without_indicators)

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
