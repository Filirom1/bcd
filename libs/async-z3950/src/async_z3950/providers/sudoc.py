"""Reusable Sudoc Z39.50 indexes and UNIMARC profile."""

import re
import unicodedata
from enum import StrEnum

from marc_records import UNIMARC_RECORD_SYNTAX_OID, parse_unimarc_iso2709

from ..profile import Z3950Profile, Z3950QueryProfile, Z3950RecordProfile


class SudocSearchIndex(StrEnum):
    TITLE = "title"
    ISBN = "isbn"
    ISSN = "issn"
    PPN = "ppn"
    AUTHOR = "author"


SUDOC_PROFILE_INDEX_ATTRIBUTES = {
    "title": ((1, 4), (4, 2)),
    "isbn": ((1, 7),),
    "issn": ((1, 8),),
    "ppn": ((1, 12),),
    "author": ((1, 1003), (4, 1)),
}
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_NONFILING_MARKERS = re.compile(r"\[xc2\]\[x(?:98|9c)\]", re.IGNORECASE)


def normalize_sudoc_unimarc_text(value: str) -> str:
    """Normalize ABES non-filing markers and control bytes in returned text."""
    value = _NONFILING_MARKERS.sub("", value)
    value = value.replace("\x98", "").replace("\x9c", "")
    value = _CONTROL_CHARACTERS.sub(" ", value)
    return unicodedata.normalize("NFC", value).strip()


SUDOC_UNIMARC_PROFILE = Z3950Profile(
    name="sudoc-unimarc",
    record=Z3950RecordProfile(
        syntax_oid=UNIMARC_RECORD_SYNTAX_OID,
        encoding="utf-8",
        element_set="F",
        parser=parse_unimarc_iso2709,
        parser_options={"text_normalizer": normalize_sudoc_unimarc_text},
    ),
    query=Z3950QueryProfile(
        index_attributes=SUDOC_PROFILE_INDEX_ATTRIBUTES,
        title_search_mode="and_words",
        author_search_mode="first_word",
        max_title_terms=4,
    ),
)
