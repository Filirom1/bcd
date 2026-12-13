"""SRU record schemas advertised by the Bibliothèque nationale de France."""

from ..profile import SRURecordProfile

BNF_UNIMARCXCHANGE_RECORD_PROFILE = SRURecordProfile(
    name="bnf-unimarcxchange",
    record_schema="unimarcxchange",
)
BNF_INTERMARCXCHANGE_RECORD_PROFILE = SRURecordProfile(
    name="bnf-intermarcxchange",
    record_schema="intermarcxchange",
)

__all__ = [
    "BNF_INTERMARCXCHANGE_RECORD_PROFILE",
    "BNF_UNIMARCXCHANGE_RECORD_PROFILE",
]
