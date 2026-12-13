"""INTERMARC format APIs provided by marc-records."""

from marc_records import (
    INTERMARC_RECORD_SYNTAX_OID,
    INTERMARCRecordError,
    map_intermarc_authority_record,
    map_intermarc_bibliographic_record,
    parse_intermarc_authority_iso2709,
    parse_intermarc_bibliographic_iso2709,
)

__all__ = [
    "INTERMARC_RECORD_SYNTAX_OID",
    "INTERMARCRecordError",
    "map_intermarc_authority_record",
    "map_intermarc_bibliographic_record",
    "parse_intermarc_authority_iso2709",
    "parse_intermarc_bibliographic_iso2709",
]
