"""MARC 21 Z39.50 profile using the format mapper in marc-records."""

from marc_records import (
    MARC21_RECORD_SYNTAX_OID,
    MARC21RecordError,
    map_marc21_bibliographic_record,
    parse_marc21_iso2709,
)

from .profile import Z3950Profile, Z3950QueryProfile, Z3950RecordProfile

MARC21_PROFILE = Z3950Profile(
    name="marc21-bibliographic",
    record=Z3950RecordProfile(
        syntax_oid=MARC21_RECORD_SYNTAX_OID,
        parser=parse_marc21_iso2709,
        encoding="auto",
    ),
    query=Z3950QueryProfile(
        index_attributes={
            "isbn": ((1, 7),),
            "issn": ((1, 8),),
            "title": ((1, 4), (4, 2)),
            "author": ((1, 1003), (4, 1)),
        },
        title_search_mode="and_words",
        author_search_mode="first_word",
    ),
)

__all__ = [
    "MARC21_PROFILE",
    "MARC21_RECORD_SYNTAX_OID",
    "MARC21RecordError",
    "map_marc21_bibliographic_record",
    "parse_marc21_iso2709",
]
