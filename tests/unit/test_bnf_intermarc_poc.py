"""Tests for the isolated BnF INTERMARC bulk-enrichment PoC."""

import pytest

from scripts.poc_bnf_intermarc_enrichment import (
    isbn13_equivalent,
    map_to_bcd,
    normalize_isbn,
    parse_record,
)


def make_iso2709_record(fields: list[tuple[str, bytes]]) -> bytes:
    directory = bytearray()
    data = bytearray()
    for tag, field in fields:
        raw = field + b"\x1e"
        directory.extend(tag.encode("ascii"))
        directory.extend(f"{len(raw):04d}{len(data):05d}".encode("ascii"))
        data.extend(raw)

    base_address = 24 + len(directory) + 1
    leader = bytearray(b" " * 24)
    leader[:5] = f"{24 + len(directory) + 1 + len(data) + 1:05d}".encode("ascii")
    leader[12:17] = f"{base_address:05d}".encode("ascii")
    return bytes(leader + directory + b"\x1e" + data + b"\x1d")


def test_parse_and_map_intermarc_fields_to_bcd_candidates():
    record = make_iso2709_record(
        [
            ("001", b"FRBNF401694800000002"),
            ("020", b"  \x1fa978-2-913982-74-1\x1fbrel."),
            ("041", b"  \x1fafre"),
            ("100", b"  \x1faMorin\x1fmDanielle"),
            ("245", b"  \x1faIl s'appelait Ca\xc3\xafd du Crin blanc"),
            ("260", b"  \x1fc\xc3\x89ditions Humussaire\x1fdDL 2005"),
            ("280", b"  \x1fa1 vol. (94 p.)\x1fcill.\x1fd31 cm"),
            ("606", b"  \x1faChevaux"),
            ("676", b"  \x1fa809"),
        ]
    )

    fields = parse_record(record)
    mapped = map_to_bcd(fields, "mon_livres_2101_I_utf8.not")

    assert mapped["source_record_id"] == "FRBNF401694800000002"
    assert mapped["isbn"] == "isbn:9782913982741"
    assert mapped["title"] == "Il s'appelait Caïd du Crin blanc"
    assert mapped["authors"] == ["Morin, Danielle"]
    assert mapped["publication_year"] == 2005
    assert mapped["language"] == "fr"
    assert mapped["binding_type"] == "hardcover"
    assert mapped["medium_type"] == "Livre"
    assert mapped["page_count"] == 94
    assert mapped["has_illustrations"] is True
    assert mapped["dimensions"] == "31 cm"
    assert mapped["dewey_number"] == "809"
    assert mapped["keywords"] == ["Chevaux"]
    assert "target_audience" not in mapped


def test_parse_record_rejects_a_mismatched_leader_length():
    record = bytearray(make_iso2709_record([("245", b"  \x1faTitre")]))
    record[:5] = b"00000"

    with pytest.raises(ValueError, match="leader record length"):
        parse_record(bytes(record))


def test_normalize_isbn_rejects_non_isbn_length():
    assert normalize_isbn("978-2-913982-74-1") == "9782913982741"
    assert normalize_isbn("isbn: 2-01-000000-5") == "2010000005"
    assert normalize_isbn("978-2-913") is None


def test_isbn10_is_canonicalized_to_isbn13():
    assert isbn13_equivalent("isbn: 2-01-000000-5") == "9782010000003"
    assert isbn13_equivalent("978-2-01-000000-3") == "9782010000003"
    assert isbn13_equivalent("2-01-000000-X") is None


def test_unverified_secondary_roles_are_not_mapped_as_authors():
    mapped = map_to_bcd(
        {
            "100": ["  \x1faAuthor\x1fmMain"],
            "700": ["  \x1faIllustrator\x1fmName\x1f4ill"],
        },
        "sample.not",
    )

    assert mapped["authors"] == ["Author, Main"]
