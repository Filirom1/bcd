"""Standard SRU record-schema profiles for common MARC XML encodings."""

from .profile import SRURecordProfile

# Parsers are intentionally optional: callers can keep the complete MARC XML
# record or supply a provider/application mapper without changing transport.
MARCXML_RECORD_PROFILE = SRURecordProfile(
    name="marcxml",
    record_schema="info:srw/schema/1/marcxml-v1.1",
)
UNIMARC_RECORD_PROFILE = SRURecordProfile(
    name="unimarc",
    record_schema="info:srw/schema/1/unimarc-v1.1",
)
