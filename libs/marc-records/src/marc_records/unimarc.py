"""UNIMARC bibliographic and authority ISO 2709/MarcXchange readers."""

import re
from collections.abc import Callable, Iterable
from typing import Optional

from .identifiers import extract_isbns
from .marc import (
    ISO2709Record,
    MARCRecordError,
    TextNormalizer,
    field_text_first as _field_text_first,
    normalize_marc_text as _normalize_marc_text,
    record_text_first as _record_text_first,
    record_text_values as _record_text_values,
    format_personal_name,
    map_authority_record,
    normalize_call_number,
    normalize_issn,
    normalize_iso639_2,
    parse_iso2709_record,
    parse_page_count,
)
from .marcxml import parse_marcxml_record

UNIMARC_RECORD_SYNTAX_OID = "1.2.840.10003.5.1"

_UNIMARC_AUTHORITY_HEADING_TAGS = frozenset(
    {"200", "210", "215", "216", "220", "230", "240", "250", "280"}
)
_UNIMARC_ILLUSTRATOR_FUNCTION_CODES = frozenset({"440", "ill", "illustrator"})


class UNIMARCRecordError(MARCRecordError):
    """Malformed or undecodable UNIMARC bibliographic/authority record."""


def map_unimarc_bibliographic_record(
    record: ISO2709Record,
    *,
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: Optional[str] = None,
    binding_type_parser: Callable[[str], Optional[str]] | None = None,
    author_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustrator_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustration_detector: Callable[[str], bool] | None = None,
    text_normalizer: TextNormalizer | None = None,
    illustrator_function_codes: Iterable[str] = _UNIMARC_ILLUSTRATOR_FUNCTION_CODES,
) -> Optional[dict[str, object]]:
    """Project common UNIMARC B fields into a normalized catalogue mapping.

    Format parsing is independent from a provider. Application-specific
    taxonomies and text normalization are opt-in callbacks.
    """

    def first(tag: str, code: str) -> Optional[str]:
        return _record_text_first(record, tag, code, text_normalizer)

    def values(tag: str, code: str) -> tuple[str, ...]:
        return _record_text_values(record, tag, code, text_normalizer)

    result: dict = {}

    isbns = extract_isbns(values("010", "a"))
    if isbns:
        result["isbn"] = isbns[0]
        result["isbns"] = isbns
    binding_statement = first("010", "b")
    if binding_statement:
        result["binding_statement"] = binding_statement
        binding_type = (
            binding_type_parser(binding_statement) if binding_type_parser is not None else None
        )
        if binding_type:
            result["binding_type"] = binding_type
    issn = normalize_issn(first("011", "a") or "")
    if issn:
        result["issn"] = issn
        result["medium_type"] = periodical_medium_type

    language = first("101", "a")
    if language:
        result["language"] = normalize_iso639_2(language)
    country = first("102", "a")
    if country:
        result["marc_country_code"] = country.upper()

    title = first("200", "a")
    if title:
        result["title"] = title
    subtitle = first("200", "e")
    if subtitle:
        result["subtitle"] = subtitle

    author_statement = first("200", "f")
    if author_statement:
        result["responsibility_statement"] = author_statement
    author_from_statement = (
        author_statement_parser(author_statement)
        if author_statement and author_statement_parser is not None
        else None
    )
    illustrator_statement = first("200", "g")
    if illustrator_statement:
        result["illustrator_statement"] = illustrator_statement
    illustrator_from_statement = (
        illustrator_statement_parser(illustrator_statement)
        if illustrator_statement and illustrator_statement_parser is not None
        else None
    )

    publisher = first("210", "c")
    if publisher:
        result["publisher"] = publisher
    publication_date = first("210", "d")
    if publication_date:
        match = re.search(r"\d{4}", publication_date)
        if match:
            result["publication_year"] = int(match.group())

    extent = first("215", "a")
    if extent:
        page_count = parse_page_count(extent)
        if page_count is not None:
            result["page_count"] = page_count
        physical_parts = [extent]
        illustrations = first("215", "c")
        if illustrations:
            if illustration_detector is None:
                result["illustration_statement"] = illustrations
            else:
                result["has_illustrations"] = illustration_detector(illustrations)
            physical_parts.append(illustrations)
        dimensions = first("215", "d")
        if dimensions:
            result["dimensions"] = dimensions
            physical_parts.append(dimensions)
        result["physical_size"] = ", ".join(physical_parts)

    collection = first("225", "a")
    if collection:
        result["collection"] = collection
    series_number = first("225", "v")
    if series_number:
        result["series_number"] = series_number
    description = first("330", "a")
    if description:
        result["description"] = description
    keywords = list(values("606", "a"))
    if keywords:
        result["keywords"] = keywords
    dewey = first("676", "a")
    if dewey:
        result["dewey_number"] = normalize_call_number(dewey)

    authors = []
    for field in record.fields:
        if field.tag in {"700", "701"}:
            surname = _field_text_first(field, "a", text_normalizer)
            forename = _field_text_first(field, "b", text_normalizer)
            author = format_personal_name(surname, forename)
            if author:
                authors.append(author)
        elif field.tag in {"710", "711", "712"}:
            organization = " ".join(
                normalized
                for code, value in field.subfields.entries
                if code in {"a", "b", "c", "d", "e", "n"}
                and (normalized := _normalize_marc_text(value, text_normalizer))
            )
            if organization:
                authors.append(organization)
    if not authors and author_from_statement:
        authors.append(author_from_statement)
    if authors:
        result["authors"] = authors

    illustrators = []
    recognized_illustrator_codes = {
        code.strip().casefold()
        for code in illustrator_function_codes
        if isinstance(code, str) and code.strip()
    }
    for field in record.fields:
        if field.tag != "702":
            continue
        functions = {
            value.strip().casefold()
            for value in field.subfields.get("4", [])
            if value.strip()
        }
        if not functions.intersection(recognized_illustrator_codes):
            continue
        surname = _field_text_first(field, "a", text_normalizer)
        forename = _field_text_first(field, "b", text_normalizer)
        illustrator = format_personal_name(surname, forename)
        if illustrator:
            illustrators.append(illustrator)
    if not illustrators and illustrator_from_statement:
        illustrators.append(illustrator_from_statement)
    if illustrators:
        result["illustrators"] = illustrators

    if not result.get("title"):
        return None
    result.setdefault("medium_type", book_medium_type)
    if default_target_audience is not None:
        result["target_audience"] = default_target_audience
    return result


def parse_unimarc_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: str | None = None,
    strict_length: bool = True,
    binding_type_parser: Callable[[str], Optional[str]] | None = None,
    author_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustrator_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustration_detector: Callable[[str], bool] | None = None,
    text_normalizer: TextNormalizer | None = None,
    illustrator_function_codes: Iterable[str] = _UNIMARC_ILLUSTRATOR_FUNCTION_CODES,
) -> dict[str, object] | None:
    """Read and map UNIMARC B; optionally normalize text for a specific provider."""
    try:
        parsed = parse_iso2709_record(record, encoding=encoding, strict_length=strict_length)
    except MARCRecordError as exc:
        raise UNIMARCRecordError(str(exc)) from exc
    return map_unimarc_bibliographic_record(
        parsed,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=binding_type_parser,
        author_statement_parser=author_statement_parser,
        illustrator_statement_parser=illustrator_statement_parser,
        illustration_detector=illustration_detector,
        text_normalizer=text_normalizer,
        illustrator_function_codes=illustrator_function_codes,
    )


def parse_unimarc_record_xml(
    xml_content,
    *,
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: Optional[str] = None,
    binding_type_parser: Callable[[str], Optional[str]] | None = None,
    author_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustrator_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustration_detector: Callable[[str], bool] | None = None,
    text_normalizer: TextNormalizer | None = None,
    illustrator_function_codes: Iterable[str] = _UNIMARC_ILLUSTRATOR_FUNCTION_CODES,
) -> Optional[dict[str, object]]:
    """Map one SRW/MarcXchange UNIMARC record or an existing XML tree.

    An empty result set or response without a record returns ``None``. Malformed
    XML raises `UNIMARCRecordError` instead of being hidden as an empty result.
    """
    try:
        record = parse_marcxml_record(xml_content)
    except MARCRecordError as exc:
        message = str(exc)
        if message == "Malformed MARCXML":
            message = "Malformed UNIMARC XML"
        elif message == "Invalid SRU numberOfRecords value":
            message = "Invalid UNIMARC record count"
        raise UNIMARCRecordError(message) from exc
    if record is None:
        return None
    return map_unimarc_bibliographic_record(
        record,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=binding_type_parser,
        author_statement_parser=author_statement_parser,
        illustrator_statement_parser=illustrator_statement_parser,
        illustration_detector=illustration_detector,
        text_normalizer=text_normalizer,
        illustrator_function_codes=illustrator_function_codes,
    )


def parse_unimarc_authority_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    preferred_tags: Iterable[str] = _UNIMARC_AUTHORITY_HEADING_TAGS,
    strict_length: bool = True,
) -> dict[str, object] | None:
    """Read and map one UNIMARC A authority record from ISO 2709 bytes."""
    try:
        parsed = parse_iso2709_record(record, encoding=encoding, strict_length=strict_length)
    except MARCRecordError as exc:
        raise UNIMARCRecordError(str(exc)) from exc
    return map_unimarc_authority_record(parsed, preferred_tags=preferred_tags)


def map_unimarc_authority_record(
    record: ISO2709Record,
    *,
    preferred_tags: Iterable[str] = _UNIMARC_AUTHORITY_HEADING_TAGS,
) -> dict[str, object] | None:
    """Map UNIMARC 2XX authority headings and 4XX variants."""
    return map_authority_record(record, preferred_tags=frozenset(preferred_tags))
