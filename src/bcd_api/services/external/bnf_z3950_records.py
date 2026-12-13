"""BnF-only ARK and cover overlays over standalone MARC format mappers."""

from typing import Optional

from async_z3950 import (
    ISO2709Record,
    MARCRecordError,
    TextNormalizer,
    map_intermarc_authority_record,
    map_intermarc_bibliographic_record,
    map_unimarc_authority_record,
    map_unimarc_bibliographic_record,
    parse_iso2709_record,
)

from .bnf import _BNF_ARK_PATTERN, _bnf_cover_image_url
from .bnf_marc_policy import (
    has_illustrations as _bnf_has_illustrations,
)
from .bnf_marc_policy import (
    parse_author_statement as _parse_bnf_author_statement,
)
from .bnf_marc_policy import (
    parse_binding_type as _parse_bnf_binding_type,
)
from .bnf_marc_policy import (
    parse_illustrator_statement as _parse_bnf_illustrator_statement,
)
from .bnf_z3950_errors import BNFZ3950Error

_BNF_BOOK_MEDIUM_TYPE = "Livre"
_BNF_PERIODICAL_MEDIUM_TYPE = "Périodique"
_BNF_TARGET_AUDIENCE = "child"
_UNIMARC_AUTHORITY_PREFERRED_TAGS = frozenset(
    {"200", "210", "215", "216", "220", "230", "240", "250", "280"}
)


def _read_bnf_iso2709_record(record: bytes, encoding: str) -> ISO2709Record:
    try:
        return parse_iso2709_record(record, encoding=encoding)
    except MARCRecordError as exc:
        raise BNFZ3950Error(f"BnF returned {exc}") from exc


def _read_bnf_intermarc_iso2709_record(record: bytes, encoding: str) -> ISO2709Record:
    if len(record) >= 23 and record[20:23] == b"45a":
        # BnF marks the zero-width implementation field with "a" in INTERMARC leaders.
        record = record[:22] + b"0" + record[23:]
    return _read_bnf_iso2709_record(record, encoding)


def _add_bnf_ark(record: ISO2709Record, mapped: Optional[dict]) -> Optional[dict]:
    if mapped is None:
        return None
    marc_country = mapped.pop("marc_country_code", None)
    if marc_country:
        if len(marc_country) == 2 and marc_country.isalpha():
            mapped["country_code"] = marc_country.upper()
        else:
            mapped["marc_country_code"] = marc_country
    control_003 = next(
        (
            value
            for field in record.fields
            if field.tag == "003"
            for value in field.subfields.get("_", [])
        ),
        "",
    )
    ark_match = _BNF_ARK_PATTERN.search(control_003)
    if ark_match:
        mapped["ark"] = ark_match.group(0)
    return mapped


def _bnf_cover_from_iso2709(record: ISO2709Record) -> Optional[str]:
    ark_value = next(
        (
            value
            for field in record.fields
            if field.tag == "003"
            for value in field.subfields.get("_", [])
        ),
        "",
    )
    ark_match = _BNF_ARK_PATTERN.search(ark_value)
    if ark_match is None:
        return None
    for field in record.fields:
        if field.tag != "856" or len(field.indicators) < 2 or field.indicators[1] != "2":
            continue
        label = next(iter(field.subfields.get("b", [])), "").strip().casefold()
        resource_id = next(iter(field.subfields.get("u", [])), "").strip()
        if label == "première de couverture" and resource_id:
            return _bnf_cover_image_url(ark_match.group(0))
    return None


def parse_bnf_intermarc_iso2709(
    record: bytes,
    encoding: str = "utf-8",
    *,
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
    return _add_bnf_ark(parsed, mapped)


def parse_bnf_intermarc_authority_iso2709(record: bytes, encoding: str = "utf-8") -> Optional[dict]:
    """Map an INTERMARC authority record and add the BnF ARK field."""
    parsed = _read_bnf_intermarc_iso2709_record(record, encoding)
    return _add_bnf_ark(parsed, map_intermarc_authority_record(parsed))


def parse_bnf_unimarc_authority_iso2709(record: bytes, encoding: str = "utf-8") -> Optional[dict]:
    """Apply BnF ARK metadata to the reusable UNIMARC authority mapper."""
    parsed = _read_bnf_iso2709_record(record, encoding)
    result = map_unimarc_authority_record(parsed, preferred_tags=_UNIMARC_AUTHORITY_PREFERRED_TAGS)
    return _add_bnf_ark(parsed, result)


def parse_bnf_unimarc_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    book_medium_type: str = _BNF_BOOK_MEDIUM_TYPE,
    periodical_medium_type: str = _BNF_PERIODICAL_MEDIUM_TYPE,
    default_target_audience: Optional[str] = _BNF_TARGET_AUDIENCE,
    text_normalizer: TextNormalizer | None = None,
) -> dict:
    """Map UNIMARC directly from ISO 2709, then add BnF ARK/cover metadata."""
    parsed = _read_bnf_iso2709_record(record, encoding)
    mapped = map_unimarc_bibliographic_record(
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
    if mapped is None:
        raise BNFZ3950Error("Could not map the returned BnF UNIMARC record")

    _add_bnf_ark(parsed, mapped)
    cover_url = _bnf_cover_from_iso2709(parsed)
    if cover_url:
        mapped["cover_url"] = cover_url
    return mapped
