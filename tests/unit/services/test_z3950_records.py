"""Offline UNIMARC/ISO 2709 parser tests based on the BnF UNIMARC B format."""

import pytest
from async_z3950 import Z3950Error
from marc_records import MARCRecordError, parse_iso2709_record, parse_unimarc_iso2709

from src.bcd_api.services.external.catalog.providers.bnf.z3950_records import (
    parse_bnf_unimarc_iso2709,
)
from tests.unit.services.marc_fixtures import make_iso2709_record


def test_parse_iso2709_record_returns_format_level_leader_and_fields():
    record = make_iso2709_record(
        [
            ("001", "", [("_", "PPN123456789")]),
            ("200", "1#", [("a", "La médiathèque"), ("e", "Une collection")]),
        ]
    )

    parsed = parse_iso2709_record(record, encoding="utf-8")

    assert parsed.leader[5:8] == "nam"
    assert parsed.fields[0].tag == "001"
    assert parsed.fields[0].subfields.entries == (("_", "PPN123456789"),)
    assert parsed.fields[1].tag == "200"
    assert parsed.fields[1].indicators == "1#"
    assert parsed.fields[1].subfields.entries == (
        ("a", "La médiathèque"),
        ("e", "Une collection"),
    )


def test_parse_iso2709_record_rejects_invalid_directory():
    with pytest.raises(MARCRecordError, match="ISO 2709"):
        parse_iso2709_record(b"not a MARC record")


def test_parse_iso2709_record_rejects_invalid_directory_entry_and_field_terminator():
    record = bytearray(make_iso2709_record([("200", "1#", [("a", "La médiathèque")])]))
    record[27:31] = b"xxxx"
    with pytest.raises(MARCRecordError, match="directory entry"):
        parse_iso2709_record(bytes(record))

    record = bytearray(make_iso2709_record([("200", "1#", [("a", "La médiathèque")])]))
    base_address = int(record[12:17])
    field_length = int(record[27:31])
    record[base_address + field_length - 1] = 0
    with pytest.raises(MARCRecordError, match="invalid ISO 2709 field"):
        parse_iso2709_record(bytes(record))


def test_parse_bnf_unimarc_bibliographic_iso2709_into_bcd_fields():
    record = make_iso2709_record(
        [
            ("001", "", [("_", "FRBNF123456789")]),
            ("003", "", [("_", "http://catalogue.bnf.fr/ark:/12148/cb123456789")]),
            ("010", "##", [("a", "9782070612758"), ("b", "rel.")]),
            ("101", "0#", [("a", "fre")]),
            ("102", "##", [("a", "FR")]),
            (
                "200",
                "1#",
                [
                    ("a", "Le Petit Prince"),
                    ("e", "Une histoire"),
                    ("f", "Antoine de Saint-Exupéry"),
                ],
            ),
            ("210", "##", [("c", "Gallimard"), ("d", "1946")]),
            ("215", "##", [("a", "1 vol. (96 p.)"), ("c", "ill. en coul."), ("d", "18 cm")]),
            ("225", "1#", [("a", "Folio"), ("v", "1")]),
            ("330", "##", [("a", "Un résumé du livre.")]),
            ("606", "##", [("a", "Romans pour la jeunesse")]),
            ("676", "##", [("a", "843")]),
            ("700", "##", [("a", "Saint-Exupéry"), ("b", "Antoine de")]),
        ]
    )

    result = parse_bnf_unimarc_iso2709(record, encoding="utf-8")

    assert result["title"] == "Le Petit Prince"
    assert result["isbn"] == "9782070612758"
    assert result["authors"] == ["Saint-Exupéry, Antoine de"]
    assert result["publisher"] == "Gallimard"
    assert result["publication_year"] == 1946
    assert result["language"] == "fr"
    assert result["country_code"] == "FR"
    assert result["collection"] == "Folio"
    assert result["series_number"] == "1"
    assert result["page_count"] == 96
    assert result["has_illustrations"] is True
    assert result["dimensions"] == "18 cm"
    assert result["description"] == "Un résumé du livre."
    assert result["keywords"] == ["Romans pour la jeunesse"]
    assert result["dewey_number"] == "843"
    assert result["ark"] == "ark:/12148/cb123456789"


def test_parse_unimarc_iso2709_is_format_level_without_bnf_cover_or_ark_fields():
    record = make_iso2709_record(
        [
            ("001", "", [("_", "PPN123456789")]),
            ("003", "", [("_", "not-a-bnf-ark")]),
            ("010", "##", [("a", "9782070612758")]),
            ("101", "0#", [("a", "Fre")]),
            ("102", "##", [("a", "fr")]),
            ("200", "1#", [("a", "La médiathèque")]),
            ("700", "##", [("a", "Camus"), ("b", "Albert")]),
        ]
    )

    result = parse_unimarc_iso2709(record)

    assert result["title"] == "La médiathèque"
    assert result["isbn"] == "9782070612758"
    assert result["language"] == "fr"
    assert result["authors"] == ["Camus, Albert"]
    assert result["marc_country_code"] == "FR"
    assert "ark" not in result
    assert "cover_url" not in result


def test_unimarc_mapping_applies_optional_provider_text_normalizer():
    record = make_iso2709_record(
        [
            ("200", "1#", [("a", "mixed case title")]),
            ("700", "##", [("a", "Example"), ("b", "Author")]),
        ]
    )

    default_result = parse_unimarc_iso2709(record)
    result = parse_unimarc_iso2709(record, text_normalizer=str.upper)

    assert default_result["title"] == "mixed case title"
    assert result["title"] == "MIXED CASE TITLE"
    assert result["authors"] == ["EXAMPLE, AUTHOR"]


def test_unimarc_mapping_preserves_provider_markers_without_a_normalizer():
    raw_title = "\x98L'\x9ce\u0301tranger"
    record = make_iso2709_record(
        [
            ("200", "1#", [("a", raw_title)]),
            ("700", "##", [("a", "Saint-Exupe\u0301ry"), ("b", "Antoine de")]),
        ]
    )

    result = parse_unimarc_iso2709(record)

    assert result["title"] == raw_title
    assert result["authors"] == ["Saint-Exupe\u0301ry, Antoine de"]


def test_parse_bnf_unimarc_maps_periodical_issn():
    record = make_iso2709_record(
        [
            ("200", "1#", [("a", "Guide national des bibliothèques")]),
            ("011", "0#", [("a", "1163-7706")]),
        ]
    )

    result = parse_bnf_unimarc_iso2709(record)

    assert result["title"] == "Guide national des bibliothèques"
    assert result["issn"] == "1163-7706"
    assert result["medium_type"] == "Périodique"


def test_parse_bnf_unimarc_respects_profile_encoding():
    record = make_iso2709_record([("200", "1#", [("a", "L'été à Paris")])], encoding="iso-8859-1")

    result = parse_bnf_unimarc_iso2709(record, encoding="iso-8859-1")

    assert result["title"] == "L'été à Paris"


def test_parse_bnf_unimarc_rejects_malformed_iso2709():
    with pytest.raises(Z3950Error, match="ISO 2709"):
        parse_bnf_unimarc_iso2709(b"not a MARC record", encoding="utf-8")
