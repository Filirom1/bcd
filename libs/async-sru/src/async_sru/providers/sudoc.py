"""SRU record schema advertised by the Sudoc catalogue."""

from ..profile import SRUQueryProfile, SRURecordProfile

SUDOC_PICA_RECORD_PROFILE = SRURecordProfile(
    name="pica",
    record_schema="pica",
)

SUDOC_PICA_QUERY_PROFILE = SRUQueryProfile(
    indexes={"isbn": "isb", "issn": "isn", "title": "mti", "author": "aut"},
)

__all__ = ["SUDOC_PICA_QUERY_PROFILE", "SUDOC_PICA_RECORD_PROFILE"]
