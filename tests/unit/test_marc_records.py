"""Tests for the reusable MARC and identifier primitives package."""

import pytest
from marc_records import (
    MARCEncodingError,
    MARCRecordError,
    extract_isbns,
    isbn_search_terms,
    normalize_isbns,
    normalize_iso639_2,
    normalize_issn,
    parse_iso2709_record,
    parse_marc21_iso2709,
    parse_marcxml_record,
    parse_unimarc_iso2709,
)

from tests.unit.services.marc_fixtures import make_iso2709_record


def test_marc_records_package_parses_iso2709_without_catalog_models():
    raw = make_iso2709_record(
        [
            ("001", "", [("_", "PPN123456789")]),
            ("200", "1#", [("a", "A portable title")]),
        ]
    )

    parsed = parse_iso2709_record(raw)

    assert parsed.control_fields["001"] == "PPN123456789"
    assert parsed.text_first("200", "a") == "A portable title"


def test_marc_records_package_exposes_format_mappers_and_normalizers():
    unimarc = make_iso2709_record(
        [
            ("010", "##", [("a", "9782800687346"), ("b", "broché")]),
            ("011", "##", [("a", "11637706")]),
            ("101", "0#", [("a", "deu")]),
            ("102", "##", [("a", "DE")]),
            ("200", "1#", [("a", "Titre"), ("f", "par Auteur"), ("g", "ill. par Dessin")]),
        ]
    )
    mapped_unimarc = parse_unimarc_iso2709(unimarc)

    assert mapped_unimarc["issn"] == "1163-7706"
    assert mapped_unimarc["language"] == "de"
    assert mapped_unimarc["binding_statement"] == "broché"
    assert mapped_unimarc["responsibility_statement"] == "par Auteur"
    assert mapped_unimarc["illustrator_statement"] == "ill. par Dessin"

    marc21 = make_iso2709_record(
        [
            ("022", "##", [("a", "11637706")]),
            ("044", "##", [("a", "gw")]),
            ("245", "10", [("a", "A title")]),
        ]
    )
    mapped_marc21 = parse_marc21_iso2709(marc21)

    assert mapped_marc21["issn"] == "1163-7706"
    assert mapped_marc21["marc_country_code"] == "GW"
    assert "country_code" not in mapped_marc21
    assert normalize_iso639_2("fra") == "fr"
    assert normalize_iso639_2("deu") == "de"
    assert normalize_iso639_2("nld") == "nl"
    assert normalize_iso639_2("zho") == "zh"
    assert normalize_issn("11637706") == "1163-7706"


def test_marc_records_package_uses_checksum_validation_for_all_isbn_helpers():
    assert normalize_isbns(["ISBN:978-2-0706-1275-8"]) == ["9782070612758"]
    assert extract_isbns(["978-2-0706-1275-8 (pbk)"]) == ["9782070612758"]
    with pytest.raises(ValueError, match="Invalid ISBN"):
        normalize_isbns(["9782070612759"])
    assert normalize_isbns(["9782070612759"], strict=False) == []


def test_isbn_search_terms_expand_both_forms_and_deduplicate_equivalent_inputs():
    assert isbn_search_terms(["9782070612758", "2070612759"]) == [
        "9782070612758",
        "2070612759",
    ]
    assert isbn_search_terms(["9791090636071"]) == ["9791090636071"]


def test_marc_records_package_preserves_explicit_marc8_failure():
    raw = bytearray(
        make_iso2709_record(
            [("200", "1#", [("a", "High-bit title é")])],
            leader=b"00000nam a2200000   4500",
        )
    )
    raw[9:10] = b" "

    with pytest.raises(MARCEncodingError, match="MARC-8 is not decoded automatically"):
        parse_iso2709_record(bytes(raw))


def test_marc_records_package_rejects_malformed_iso2709():
    with pytest.raises(MARCRecordError):
        parse_iso2709_record(b"not MARC")


def test_marc_records_package_reads_namespace_agnostic_sru_marcxml():
    xml = b"""<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/"
      xmlns:marc="http://www.loc.gov/MARC21/slim">
      <zs:numberOfRecords>1</zs:numberOfRecords><zs:records><zs:record>
      <zs:recordData><marc:record><marc:leader>00000nam a2200000   4500</marc:leader>
      <marc:controlfield tag="001">ID-1</marc:controlfield>
      <marc:datafield tag="245" ind1="1" ind2="0">
      <marc:subfield code="a">Title</marc:subfield>
      <marc:subfield code="a"> : subtitle</marc:subfield>
      </marc:datafield></marc:record></zs:recordData></zs:record></zs:records>
      </zs:searchRetrieveResponse>"""

    parsed = parse_marcxml_record(xml)

    assert parsed is not None
    assert parsed.leader == "00000nam a2200000   4500"
    assert parsed.control_fields["001"] == "ID-1"
    assert parsed.values("245", "a") == ("Title", " : subtitle")
    assert parsed.fields[-1].indicators == "10"


def test_marc_records_package_reads_marcxchange_and_returns_none_for_empty_sru():
    xml = b"""<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">
      <numberOfRecords>1</numberOfRecords><records><record><recordData>
      <record xmlns="info:lc/xmlns/marcxchange-v2">
      <controlfield tag="001">PPN-1</controlfield>
      <datafield tag="200" ind1="1" ind2=" ">
      <subfield code="a">Titre</subfield></datafield>
      </record></recordData></record></records></searchRetrieveResponse>"""

    parsed = parse_marcxml_record(xml)

    assert parsed is not None
    assert parsed.control_fields["001"] == "PPN-1"
    assert parsed.text_first("200", "a") == "Titre"
    assert (
        parse_marcxml_record(
            b'<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">'
            b"<zs:numberOfRecords>0</zs:numberOfRecords></zs:searchRetrieveResponse>"
        )
        is None
    )
