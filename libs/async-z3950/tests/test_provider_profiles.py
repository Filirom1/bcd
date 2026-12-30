"""Public provider profiles expose their formats and indexes."""

from async_z3950 import (
    BNF_INTERMARC_PROFILE,
    BNF_PROFILE_INDEX_ATTRIBUTES,
    BNF_UNIMARC_PROFILE,
    SUDOC_PROFILE_INDEX_ATTRIBUTES,
    SUDOC_UNIMARC_PROFILE,
    normalize_sudoc_unimarc_text,
)
from async_z3950.providers.bnf import parse_bnf_intermarc_bibliographic_iso2709
from marc_fixtures import make_iso2709_record
from marc_records import parse_unimarc_iso2709


def test_bnf_profiles_expose_provider_formats_and_indexes():
    assert BNF_INTERMARC_PROFILE.record.parser is parse_bnf_intermarc_bibliographic_iso2709
    assert BNF_UNIMARC_PROFILE.record.parser is parse_unimarc_iso2709
    assert BNF_PROFILE_INDEX_ATTRIBUTES["isbn"] == ((1, 7), (2, 3), (3, 3), (4, 2))
    assert BNF_INTERMARC_PROFILE.catalog.isbn_query_batch_limit == 25
    assert "default_target_audience" not in BNF_UNIMARC_PROFILE.record.parser_options


def test_bnf_intermarc_parser_accepts_the_provider_leader_marker():
    raw = bytearray(
        make_iso2709_record(
            [("245", "10", [("a", "BnF INTERMARC title")])],
        )
    )
    raw[20:23] = b"45a"

    assert BNF_INTERMARC_PROFILE.record.parser(bytes(raw)) == {
        "title": "BnF INTERMARC title",
        "medium_type": "book",
    }


def test_sudoc_profile_exposes_its_indexes_and_provider_text_normalizer():
    assert SUDOC_PROFILE_INDEX_ATTRIBUTES["ppn"] == ((1, 12),)
    assert SUDOC_UNIMARC_PROFILE.query.title_search_mode == "and_words"
    assert SUDOC_UNIMARC_PROFILE.record.parser_options["text_normalizer"] is (
        normalize_sudoc_unimarc_text
    )
    assert "target_audience" not in SUDOC_UNIMARC_PROFILE.record.parser_options
    assert normalize_sudoc_unimarc_text("[xc2][x98]Le titre\x9c") == "Le titre"
