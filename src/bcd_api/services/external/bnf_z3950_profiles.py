"""Declarative BnF Z39.50 indexes and format profiles."""

from enum import StrEnum

from async_z3950 import (
    INTERMARC_RECORD_SYNTAX_OID,
    UNIMARC_RECORD_SYNTAX_OID,
    Z3950CatalogPolicy,
    Z3950Profile,
    Z3950QueryProfile,
    Z3950RecordProfile,
)

from .bnf_z3950_records import (
    parse_bnf_intermarc_authority_iso2709,
    parse_bnf_intermarc_iso2709,
    parse_bnf_unimarc_authority_iso2709,
    parse_bnf_unimarc_iso2709,
)

_BNF_INTERMARC_OID = INTERMARC_RECORD_SYNTAX_OID
_BNF_UNIMARC_OID = UNIMARC_RECORD_SYNTAX_OID
_MAX_ISBN_BATCH = 25
_MAX_ISBN_BATCH_SIZE = 1000
_MATERIAL_TYPES = frozenset({"am", "as", "c", "d", "e", "f", "j", "i", "g", "m", "l", "k"})


class BNFSearchIndex(StrEnum):
    """Search indexes declared in the BnF Z39.50 profile."""

    TITLE_WORDS = "title_words"
    TITLE_PREFIX = "title_prefix"
    SERIES_WORDS = "series_words"
    SERIES_PREFIX = "series_prefix"
    ISBN = "isbn"
    ISSN = "issn"
    ISMN = "ismn"
    INTERNAL_NUMBER = "internal_number"
    DEWEY = "dewey"
    SUBJECT_HEADING = "subject_heading"
    PUBLICATION_DATE = "publication_date"
    LANGUAGE = "language"
    GEOGRAPHIC_AREA = "geographic_area"
    AUTHOR_WORDS = "author_words"
    AUTHOR_PREFIX = "author_prefix"
    PERSONAL_AUTHOR = "personal_author"
    CORPORATE_AUTHOR = "corporate_author"
    PERSONAL_AUTHOR_PREFIX = "personal_author_prefix"
    CORPORATE_AUTHOR_PREFIX = "corporate_author_prefix"
    ANY_BIBLIOGRAPHIC_WORD = "any_bibliographic_word"
    PUBLISHER = "publisher"
    ARK = "ark"
    ISRC = "isrc"
    URN = "urn"
    EAN = "ean"
    AUTHORITY_WORDS = "authority_words"
    AUTHORITY_FORM = "authority_form"


_PROFILE_INDEX_ATTRIBUTES: dict[BNFSearchIndex, tuple[tuple[int, int], ...]] = {
    BNFSearchIndex.TITLE_WORDS: ((1, 4), (4, 2)),
    BNFSearchIndex.TITLE_PREFIX: ((1, 4),),
    BNFSearchIndex.SERIES_WORDS: ((1, 5), (2, 3), (4, 2)),
    BNFSearchIndex.SERIES_PREFIX: ((1, 5), (2, 3), (4, 1)),
    BNFSearchIndex.ISBN: ((1, 7), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.ISSN: ((1, 8), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.ISMN: ((1, 9), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.INTERNAL_NUMBER: ((1, 12), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.DEWEY: ((1, 13),),
    BNFSearchIndex.SUBJECT_HEADING: ((1, 21), (4, 6)),
    BNFSearchIndex.PUBLICATION_DATE: ((1, 31), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.LANGUAGE: ((1, 54), (5, 1)),
    BNFSearchIndex.GEOGRAPHIC_AREA: ((1, 55), (2, 3), (4, 2)),
    BNFSearchIndex.AUTHOR_WORDS: ((1, 1003), (4, 2)),
    BNFSearchIndex.AUTHOR_PREFIX: ((1, 1003), (4, 1)),
    BNFSearchIndex.PERSONAL_AUTHOR: ((1, 1004), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.CORPORATE_AUTHOR: ((1, 1005), (2, 3), (3, 2), (4, 6)),
    BNFSearchIndex.PERSONAL_AUTHOR_PREFIX: ((1, 1004), (2, 3), (3, 3), (4, 1)),
    BNFSearchIndex.CORPORATE_AUTHOR_PREFIX: ((1, 1005), (2, 3), (3, 2), (4, 1)),
    BNFSearchIndex.ANY_BIBLIOGRAPHIC_WORD: ((1, 1016),),
    BNFSearchIndex.PUBLISHER: ((1, 1018),),
    BNFSearchIndex.ARK: ((1, 1032), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.ISRC: ((1, 1091), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.URN: ((1, 1209), (2, 3), (3, 3), (4, 3)),
    BNFSearchIndex.EAN: ((1, 1214),),
    BNFSearchIndex.AUTHORITY_WORDS: ((1, 2016),),
    BNFSearchIndex.AUTHORITY_FORM: ((1, 2017),),
}

BNF_PROFILE_INDEX_ATTRIBUTES = {
    index.value: attributes for index, attributes in _PROFILE_INDEX_ATTRIBUTES.items()
}
BNF_PROFILE_INDEX_ATTRIBUTES.update(
    {
        "title": _PROFILE_INDEX_ATTRIBUTES[BNFSearchIndex.TITLE_WORDS],
        "author": _PROFILE_INDEX_ATTRIBUTES[BNFSearchIndex.AUTHOR_WORDS],
        "any": _PROFILE_INDEX_ATTRIBUTES[BNFSearchIndex.ANY_BIBLIOGRAPHIC_WORD],
        "material_type": ((1, 1031),),
    }
)
_BNF_AUTHORITY_INDEXES = frozenset(
    {BNFSearchIndex.AUTHORITY_WORDS.value, BNFSearchIndex.AUTHORITY_FORM.value}
)
_BNF_RECORD_PARSER_OPTIONS = {
    "book_medium_type": "Livre",
    "periodical_medium_type": "Périodique",
    "default_target_audience": "child",
}

BNF_INTERMARC_PROFILE = Z3950Profile(
    name="bnf-intermarc",
    protocol_label="z3950-intermarc",
    record=Z3950RecordProfile(
        syntax_oid=_BNF_INTERMARC_OID,
        parser=parse_bnf_intermarc_iso2709,
        encoding="utf-8",
        authority_parser=parse_bnf_intermarc_authority_iso2709,
        parser_options=_BNF_RECORD_PARSER_OPTIONS,
    ),
    query=Z3950QueryProfile(index_attributes=BNF_PROFILE_INDEX_ATTRIBUTES),
    catalog=Z3950CatalogPolicy(
        source_name="bnf",
        log_label="BnF Z39.50/INTERMARC",
        isbn_query_batch_limit=_MAX_ISBN_BATCH,
        isbn_bulk_batch_size=_MAX_ISBN_BATCH_SIZE,
    ),
)

BNF_UNIMARC_PROFILE = Z3950Profile(
    name="bnf-unimarc",
    protocol_label="z3950-unimarc",
    record=Z3950RecordProfile(
        syntax_oid=_BNF_UNIMARC_OID,
        parser=parse_bnf_unimarc_iso2709,
        encoding="utf-8",
        authority_parser=parse_bnf_unimarc_authority_iso2709,
        parser_options=_BNF_RECORD_PARSER_OPTIONS,
    ),
    query=Z3950QueryProfile(index_attributes=BNF_PROFILE_INDEX_ATTRIBUTES),
    catalog=Z3950CatalogPolicy(
        source_name="bnf",
        log_label="BnF Z39.50/UNIMARC",
        isbn_query_batch_limit=_MAX_ISBN_BATCH,
        isbn_bulk_batch_size=_MAX_ISBN_BATCH_SIZE,
    ),
)
