"""Reusable BnF Z39.50 indexes and record-format profiles."""

from enum import StrEnum

from marc_records import (
    INTERMARC_RECORD_SYNTAX_OID,
    parse_intermarc_authority_iso2709,
    parse_intermarc_bibliographic_iso2709,
)
from ..profile import Z3950CatalogPolicy, Z3950Profile, Z3950QueryProfile, Z3950RecordProfile
from marc_records import (
    UNIMARC_RECORD_SYNTAX_OID,
    parse_unimarc_authority_iso2709,
    parse_unimarc_iso2709,
)

MAX_ISBN_QUERY_BATCH = 25
MAX_ISBN_BULK_BATCH_SIZE = 1000


def normalize_bnf_intermarc_leader(record: bytes) -> bytes:
    """Normalize the BnF INTERMARC zero-width implementation marker."""
    if len(record) >= 23 and record[20:23] == b"45a":
        return record[:22] + b"0" + record[23:]
    return record


def parse_bnf_intermarc_bibliographic_iso2709(record: bytes, **options):
    """Parse one BnF INTERMARC bibliographic record."""
    return parse_intermarc_bibliographic_iso2709(normalize_bnf_intermarc_leader(record), **options)


def parse_bnf_intermarc_authority_iso2709(record: bytes, **options):
    """Parse one BnF INTERMARC authority record."""
    return parse_intermarc_authority_iso2709(normalize_bnf_intermarc_leader(record), **options)


class BNFSearchIndex(StrEnum):
    """Indexes published for the BnF Z39.50 gateway."""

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


_INDEX_ATTRIBUTES = {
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
    index.value: attributes for index, attributes in _INDEX_ATTRIBUTES.items()
}
BNF_PROFILE_INDEX_ATTRIBUTES.update(
    {
        "title": _INDEX_ATTRIBUTES[BNFSearchIndex.TITLE_WORDS],
        "author": _INDEX_ATTRIBUTES[BNFSearchIndex.AUTHOR_WORDS],
        "any": _INDEX_ATTRIBUTES[BNFSearchIndex.ANY_BIBLIOGRAPHIC_WORD],
        "material_type": ((1, 1031),),
    }
)

BNF_INTERMARC_PROFILE = Z3950Profile(
    name="bnf-intermarc",
    record=Z3950RecordProfile(
        syntax_oid=INTERMARC_RECORD_SYNTAX_OID,
        parser=parse_bnf_intermarc_bibliographic_iso2709,
        authority_parser=parse_bnf_intermarc_authority_iso2709,
        encoding="utf-8",
    ),
    query=Z3950QueryProfile(index_attributes=BNF_PROFILE_INDEX_ATTRIBUTES),
    catalog=Z3950CatalogPolicy(
        log_label="BnF Z39.50/INTERMARC",
        isbn_query_batch_limit=MAX_ISBN_QUERY_BATCH,
        isbn_bulk_batch_size=MAX_ISBN_BULK_BATCH_SIZE,
    ),
)

BNF_UNIMARC_PROFILE = Z3950Profile(
    name="bnf-unimarc",
    record=Z3950RecordProfile(
        syntax_oid=UNIMARC_RECORD_SYNTAX_OID,
        parser=parse_unimarc_iso2709,
        authority_parser=parse_unimarc_authority_iso2709,
        encoding="utf-8",
    ),
    query=Z3950QueryProfile(index_attributes=BNF_PROFILE_INDEX_ATTRIBUTES),
    catalog=Z3950CatalogPolicy(
        log_label="BnF Z39.50/UNIMARC",
        isbn_query_batch_limit=MAX_ISBN_QUERY_BATCH,
        isbn_bulk_batch_size=MAX_ISBN_BULK_BATCH_SIZE,
    ),
)

BNF_AUTHORITY_INDEXES = frozenset(
    {BNFSearchIndex.AUTHORITY_WORDS.value, BNFSearchIndex.AUTHORITY_FORM.value}
)
