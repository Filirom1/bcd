"""BnF-only ARK and cover overlays over standalone MARC format mappers."""

from typing import Optional

from async_z3950 import normalize_bnf_intermarc_leader
from marc_records import (
    ISO2709Record,
    MARCRecordError,
    TextNormalizer,
    map_intermarc_authority_record,
    map_intermarc_bibliographic_record,
    map_unimarc_authority_record,
    parse_iso2709_record,
)
from .records import map_bnf_unimarc_record

from .marc_policy import (
    has_illustrations as _bnf_has_illustrations,
)
from .marc_policy import (
    parse_author_statement as _parse_bnf_author_statement,
)
from .marc_policy import (
    parse_binding_type as _parse_bnf_binding_type,
)
from .marc_policy import (
    parse_illustrator_statement as _parse_bnf_illustrator_statement,
)
from .ark import add_bnf_metadata
from .z3950_errors import BNFZ3950Error

_BNF_BOOK_MEDIUM_TYPE = "Livre"
_BNF_PERIODICAL_MEDIUM_TYPE = "Périodique"
_BNF_TARGET_AUDIENCE = "child"


def _read_bnf_iso2709_record(record: bytes, encoding: str) -> ISO2709Record:
    try:
        return parse_iso2709_record(record, encoding=encoding)
    except MARCRecordError as exc:
        raise BNFZ3950Error(f"BnF returned {exc}") from exc


def _read_bnf_intermarc_iso2709_record(record: bytes, encoding: str) -> ISO2709Record:
    return _read_bnf_iso2709_record(normalize_bnf_intermarc_leader(record), encoding)


def parse_bnf_intermarc_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    book_medium_type: str = _BNF_BOOK_MEDIUM_TYPE,
    periodical_medium_type: str = _BNF_PERIODICAL_MEDIUM_TYPE,
    default_target_audience: Optional[str] = _BNF_TARGET_AUDIENCE,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[dict]:
    """Map an INTERMARC bibliographic record and add the BnF ARK field."""
    parsed = _read_bnf_intermarc_iso2709_record(record, encoding)
    mapped = map_intermarc_bibliographic_record(
        parsed,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=_parse_bnf_binding_type,
        author_statement_parser=_parse_bnf_author_statement,
        illustrator_statement_parser=_parse_bnf_illustrator_statement,
        illustration_detector=_bnf_has_illustrations,
        text_normalizer=text_normalizer,
    )
    return add_bnf_metadata(parsed, mapped)


def parse_bnf_intermarc_authority_iso2709(record: bytes, encoding: str = "utf-8") -> Optional[dict]:
    """Map an INTERMARC authority record and add the BnF ARK field."""
    parsed = _read_bnf_intermarc_iso2709_record(record, encoding)
    return add_bnf_metadata(
        parsed, map_intermarc_authority_record(parsed), include_cover=False
    )


def parse_bnf_unimarc_authority_iso2709(record: bytes, encoding: str = "utf-8") -> Optional[dict]:
    """Apply BnF ARK metadata to the reusable UNIMARC authority mapper."""
    parsed = _read_bnf_iso2709_record(record, encoding)
    result = map_unimarc_authority_record(parsed)
    return add_bnf_metadata(parsed, result, include_cover=False)


def parse_bnf_unimarc_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    book_medium_type: str = _BNF_BOOK_MEDIUM_TYPE,
    periodical_medium_type: str = _BNF_PERIODICAL_MEDIUM_TYPE,
    default_target_audience: Optional[str] = _BNF_TARGET_AUDIENCE,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[dict]:
    """Map UNIMARC directly from ISO 2709, then add BnF ARK/cover metadata."""
    parsed = _read_bnf_iso2709_record(record, encoding)
    mapped = map_bnf_unimarc_record(
        parsed,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        text_normalizer=text_normalizer,
    )
    return mapped
