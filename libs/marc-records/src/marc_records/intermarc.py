"""Format-level INTERMARC bibliographic and authority mappings."""

import re
from collections.abc import Callable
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

INTERMARC_RECORD_SYNTAX_OID = "1.2.840.10003.5.2"

_SUBJECT_TAGS = frozenset(f"{tag:03d}" for tag in range(600, 611))
_AUTHOR_FUNCTION_CODES = frozenset({"0070", "0072"})
_AUTHORITY_PREFERRED_TAGS = frozenset(
    {"100", "110", "123", "141", "144", "145"} | {f"{tag:03d}" for tag in range(160, 179)}
)


class INTERMARCRecordError(MARCRecordError):
    """Malformed or undecodable INTERMARC ISO 2709 record."""


def map_intermarc_bibliographic_record(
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
) -> Optional[dict[str, object]]:
    """Project standard INTERMARC B fields; application policies are callbacks."""

    def first(tag: str, code: str) -> Optional[str]:
        return _record_text_first(record, tag, code, text_normalizer)

    def values(tag: str, code: str) -> tuple[str, ...]:
        return _record_text_values(record, tag, code, text_normalizer)

    title = first("245", "a")
    if not title:
        return None
    result: dict = {"title": title, "medium_type": book_medium_type}
    if default_target_audience is not None:
        result["target_audience"] = default_target_audience

    isbns = extract_isbns(values("020", "a"))
    if isbns:
        result["isbn"] = isbns[0]
        result["isbns"] = isbns

    issn = normalize_issn(first("022", "a") or "")
    if issn:
        result["issn"] = issn
        result["medium_type"] = periodical_medium_type
    subtitle = first("245", "e")
    if subtitle:
        result["subtitle"] = subtitle

    binding = first("020", "b")
    if binding:
        result["binding_statement"] = binding
        if binding_type_parser is not None:
            binding_type = binding_type_parser(binding)
            if binding_type:
                result["binding_type"] = binding_type

    publisher = first("260", "c")
    if publisher:
        result["publisher"] = publisher
    publication_date = first("260", "d")
    if publication_date:
        year = re.search(r"\b\d{4}\b", publication_date)
        if year:
            result["publication_year"] = int(year.group())

    extent = first("280", "a")
    if extent:
        page_count = parse_page_count(extent)
        if page_count is not None:
            result["page_count"] = page_count
        physical_parts = [extent]
        illustrations = first("280", "c")
        if illustrations:
            if illustration_detector is None:
                result["illustration_statement"] = illustrations
            else:
                result["has_illustrations"] = illustration_detector(illustrations)
            physical_parts.append(illustrations)
        dimensions = first("280", "d")
        if dimensions:
            result["dimensions"] = dimensions
            physical_parts.append(dimensions)
        result["physical_size"] = ", ".join(physical_parts)

    collection = first("290", "a")
    if collection:
        result["collection"] = collection
    series_number = first("290", "v")
    if series_number:
        result["series_number"] = series_number
    summary = first("330", "a") or first("830", "a")
    if summary:
        result["description"] = summary

    control_data = record.control_fields.get("008", "")
    country = control_data[29:31].strip() if len(control_data) >= 31 else ""
    if country:
        result["marc_country_code"] = country.upper()
    language = control_data[31:34].strip() if len(control_data) >= 34 else ""
    if language:
        result["language"] = normalize_iso639_2(language)

    dewey = first("676", "i")
    if dewey:
        result["dewey_number"] = normalize_call_number(dewey)
    keywords = []
    for field in record.fields:
        if field.tag not in _SUBJECT_TAGS:
            continue
        keywords.extend(
            normalized
            for value in field.subfields.get("a", [])
            if (normalized := _normalize_marc_text(value, text_normalizer))
        )
    keywords.extend(values("689", "q") + values("689", "a"))
    if keywords:
        result["keywords"] = keywords

    authors = []
    for field in record.fields:
        if field.tag not in {"100", "700"}:
            continue
        functions = {value.strip() for value in field.subfields.get("4", []) if value.strip()}
        if field.tag == "700" and functions and not functions.intersection(_AUTHOR_FUNCTION_CODES):
            continue
        surname = _field_text_first(field, "a", text_normalizer)
        forename = _field_text_first(field, "m", text_normalizer) or _field_text_first(
            field, "b", text_normalizer
        )
        author = format_personal_name(surname, forename)
        if author:
            authors.append(author)
    responsibility_statements = values("245", "f")
    if responsibility_statements:
        result["responsibility_statement"] = responsibility_statements[0]
    if not authors and author_statement_parser is not None:
        for statement in responsibility_statements:
            author = author_statement_parser(statement)
            if author:
                authors.append(author)
                break
    if authors:
        result["authors"] = authors

    illustrator_statements = values("245", "g")
    if illustrator_statements:
        result["illustrator_statement"] = illustrator_statements[0]
    if illustrator_statement_parser is not None:
        illustrators = [
            name
            for statement in illustrator_statements
            if (name := illustrator_statement_parser(statement))
        ]
        if illustrators:
            result["illustrators"] = illustrators
    return result


def parse_intermarc_bibliographic_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: Optional[str] = None,
    strict_length: bool = True,
    binding_type_parser: Callable[[str], Optional[str]] | None = None,
    author_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustrator_statement_parser: Callable[[str], Optional[str]] | None = None,
    illustration_detector: Callable[[str], bool] | None = None,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[dict[str, object]]:
    """Read and map one INTERMARC B bibliographic record."""
    try:
        parsed = parse_iso2709_record(record, encoding=encoding, strict_length=strict_length)
    except MARCRecordError as exc:
        raise INTERMARCRecordError(str(exc)) from exc
    return map_intermarc_bibliographic_record(
        parsed,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=binding_type_parser,
        author_statement_parser=author_statement_parser,
        illustrator_statement_parser=illustrator_statement_parser,
        illustration_detector=illustration_detector,
        text_normalizer=text_normalizer,
    )


def map_intermarc_authority_record(record: ISO2709Record) -> Optional[dict[str, object]]:
    """Map INTERMARC authority-form and variant fields without provider policy."""
    return map_authority_record(record, preferred_tags=_AUTHORITY_PREFERRED_TAGS)


def parse_intermarc_authority_iso2709(
    record: bytes, *, encoding: str = "utf-8", strict_length: bool = True
) -> Optional[dict[str, object]]:
    """Read and map one INTERMARC A authority record."""
    try:
        parsed = parse_iso2709_record(record, encoding=encoding, strict_length=strict_length)
    except MARCRecordError as exc:
        raise INTERMARCRecordError(str(exc)) from exc
    return map_intermarc_authority_record(parsed)
