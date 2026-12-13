"""Provider-neutral mappings for ISO 2709 INTERMARC records."""

from marc_records import (
    map_intermarc_authority_record,
    map_intermarc_bibliographic_record,
    parse_iso2709_record,
)

from tests.unit.services.marc_fixtures import make_iso2709_record


def test_intermarc_bibliographic_format_mapping_has_no_bnf_metadata():
    control_008 = list(" " * 46)
    control_008[0:6] = "130422"
    control_008[6] = "s"
    control_008[7:11] = "2013"
    control_008[29:31] = "fr"
    control_008[31:34] = "fre"
    record = make_iso2709_record(
        [
            ("003", "", [("_", "http://catalogue.bnf.fr/ark:/12148/cb123456789")]),
            ("008", "", [("_", "".join(control_008))]),
            ("020", "  ", [("a", "978-2-07-061275-8"), ("b", "rel.")]),
            ("100", "  ", [("a", "Quénot"), ("m", "Katherine")]),
            (
                "245",
                "1 ",
                [("a", "Le Petit Prince"), ("e", "Une aventure"), ("f", "Katherine Quenot")],
            ),
            ("260", "  ", [("c", "Gallimard"), ("d", "DL 2013")]),
        ]
    )

    result = map_intermarc_bibliographic_record(parse_iso2709_record(record))

    assert result["title"] == "Le Petit Prince"
    assert result["isbn"] == "9782070612758"
    assert result["authors"] == ["Quénot, Katherine"]
    assert result["publisher"] == "Gallimard"
    assert result["publication_year"] == 2013
    assert result["marc_country_code"] == "FR"
    assert result["language"] == "fr"
    assert "ark" not in result


def test_intermarc_authority_format_mapping_preserves_forms_without_bnf_ark():
    record = make_iso2709_record(
        [
            ("001", "", [("_", "AUTH123")]),
            ("003", "", [("_", "http://catalogue.bnf.fr/ark:/12148/cb123456789")]),
            ("100", "  ", [("a", "Allegri"), ("m", "Gregorio")]),
            ("400", "  ", [("a", "Alegri, Grégorio")]),
        ]
    )

    result = map_intermarc_authority_record(parse_iso2709_record(record))

    assert result["authority_id"] == "AUTH123"
    assert result["label"] == "Allegri"
    assert result["preferred_forms"] == ["Allegri"]
    assert result["rejected_forms"] == ["Alegri, Grégorio"]
    assert "ark" not in result
