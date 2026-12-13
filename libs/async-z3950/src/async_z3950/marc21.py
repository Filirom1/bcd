"""Reusable MARC 21 bibliographic record mapper and default Bib-1 profile."""

import re
from collections.abc import Callable
from typing import Optional

from .identifiers import extract_isbns
from .marc import (
    ISO2709Record,
    MARCRecordError,
    TextNormalizer,
    _field_text_first,
    _normalize_marc_text,
    _record_text_first,
    _record_text_values,
    normalize_call_number,
    normalize_iso639_2,
    parse_iso2709_record,
    parse_page_count,
)
from .profile import Z3950Profile, Z3950QueryProfile, Z3950RecordProfile
from .records import CatalogRecord

MARC21_RECORD_SYNTAX_OID = "1.2.840.10003.5.10"


class MARC21RecordError(MARCRecordError):
    """Malformed MARC 21 ISO 2709 bibliographic record."""


def _clean_display(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().rstrip(" ,/:;")


def _name(field, text_normalizer: TextNormalizer | None = None) -> Optional[str]:
    name = _clean_display(_field_text_first(field, "a", text_normalizer) or "")
    if not name:
        return None
    given = _clean_display(_field_text_first(field, "b", text_normalizer) or "")
    if given and "," not in name:
        return f"{name}, {given}"
    return name


def _relationship_codes(field) -> set[str]:
    codes = set()
    for value in (*field.subfields.get("4", []), *field.subfields.get("e", [])):
        codes.update(re.findall(r"[a-z]+", value.lower()))
    return codes


def _publication_year(values: list[str], fixed_field: str) -> Optional[int]:
    for value in values:
        match = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", value)
        if match:
            return int(match.group(1))
    year = fixed_field[7:11] if len(fixed_field) >= 11 else ""
    return int(year) if year.isdigit() and 1000 <= int(year) <= 2100 else None


def map_marc21_bibliographic_record(
    record: ISO2709Record,
    *,
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: Optional[str] = None,
    binding_type_parser: Callable[[str], Optional[str]] | None = None,
    illustration_detector: Callable[[str], bool] | None = None,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[CatalogRecord]:
    """Map a parsed MARC 21 bibliographic record to normalized catalogue fields.

    The mapper accepts the common MARC 21 bibliographic tags and is independent
    of Koha or any other provider. Applications can provide their own medium
    and audience vocabularies through the keyword options.
    """
    fields = record.fields
    result: dict = {}

    def first(tag: str, code: str) -> Optional[str]:
        return _record_text_first(record, tag, code, text_normalizer)

    def values(tag: str, code: str) -> tuple[str, ...]:
        return _record_text_values(record, tag, code, text_normalizer)

    isbns = extract_isbns(values("020", "a"))
    if isbns:
        result["isbn"] = isbns[0]
        result["isbns"] = isbns
    issn = first("022", "a")
    if issn:
        compact_issn = re.sub(r"[^0-9Xx]", "", issn).upper()
        if re.fullmatch(r"[0-9]{7}[0-9X]", compact_issn):
            result["issn"] = f"{compact_issn[:4]}-{compact_issn[4:]}"

    fixed_field = record.first("008", "_") or ""
    language = first("041", "a")
    if not language and len(fixed_field) >= 38:
        language = fixed_field[35:38].strip()
    if language and language not in {"|||", "und", "zxx"}:
        result["language"] = normalize_iso639_2(language)

    country = first("044", "a")
    if not country and len(fixed_field) >= 18:
        country = fixed_field[15:18].strip()
    normalized_country = (country or "").rstrip("# ")
    if normalized_country and normalized_country not in {"|||", "xx"}:
        result["marc_country_code"] = normalized_country

    title = first("245", "a")
    if title:
        result["title"] = _clean_display(title)
    subtitle = first("245", "b")
    if subtitle:
        result["subtitle"] = _clean_display(subtitle)

    publication_fields = [
        field
        for field in fields
        if field.tag == "264" and len(field.indicators) > 1 and field.indicators[1] == "1"
    ]
    if not publication_fields:
        publication_fields = [field for field in fields if field.tag == "260"]
    publishers = [
        publisher
        for field in publication_fields
        for value in field.subfields.get("b", [])
        if (publisher := _clean_display(_normalize_marc_text(value, text_normalizer)))
    ]
    if publishers:
        result["publisher"] = publishers[0]
    publication_dates = [
        _normalize_marc_text(value, text_normalizer)
        for field in publication_fields
        for value in field.subfields.get("c", [])
    ]
    year = _publication_year(publication_dates, fixed_field)
    if year is not None:
        result["publication_year"] = year

    extent = first("300", "a")
    illustrations = first("300", "b")
    dimensions = first("300", "c")
    if extent:
        page_count = parse_page_count(extent)
        if page_count is not None:
            result["page_count"] = page_count
    if extent or illustrations or dimensions:
        if illustrations:
            if illustration_detector is None:
                result["illustration_statement"] = _clean_display(illustrations)
            else:
                result["has_illustrations"] = illustration_detector(illustrations)
        if dimensions:
            result["dimensions"] = _clean_display(dimensions)
        result["physical_size"] = ", ".join(
            _clean_display(value)
            for value in (extent, illustrations, dimensions)
            if value and _clean_display(value)
        )

    series = first("490", "a") or first("830", "a")
    if series:
        result["collection"] = _clean_display(series)
    series_number = first("490", "v") or first("830", "v")
    if series_number:
        result["series_number"] = _clean_display(series_number)

    description = first("520", "a")
    if description:
        result["description"] = _clean_display(description)

    keywords = []
    seen_keywords = set()
    for field in fields:
        if field.tag not in {"650", "651", "653", "655"}:
            continue
        parts = [
            part.rstrip(".")
            for code in ("a", "b", "x", "y", "z", "v")
            for value in field.subfields.get(code, [])
            if (part := _clean_display(_normalize_marc_text(value, text_normalizer)))
        ]
        keyword = " — ".join(parts)
        if keyword and keyword.casefold() not in seen_keywords:
            seen_keywords.add(keyword.casefold())
            keywords.append(keyword)
    if keywords:
        result["keywords"] = keywords

    dewey = next(
        (
            normalize_call_number(value)
            for value in values("082", "a")
            if re.match(r"^\s*\d", value)
        ),
        None,
    )
    if dewey:
        result["dewey_number"] = dewey

    main_authors = []
    for field in fields:
        if field.tag not in {"100", "110", "111"}:
            continue
        name = _name(field, text_normalizer)
        if name and name not in main_authors:
            main_authors.append(name)

    added_authors = []
    illustrators = []
    for field in fields:
        if field.tag not in {"700", "710", "711"}:
            continue
        name = _name(field, text_normalizer)
        if not name:
            continue
        relationships = _relationship_codes(field)
        if relationships.intersection({"ill", "illustrator", "illustrated"}):
            if name not in illustrators:
                illustrators.append(name)
        elif relationships.intersection(
            {"aut", "author", "cre", "creator", "cmp", "writer", "ctb"}
        ) or (not relationships and not main_authors):
            if name not in added_authors:
                added_authors.append(name)
    authors = main_authors + [name for name in added_authors if name not in main_authors]
    if authors:
        result["authors"] = authors
    if illustrators:
        result["illustrators"] = illustrators

    binding_statement = first("020", "q")
    if binding_statement:
        if binding_type_parser is None:
            result["binding_statement"] = _clean_display(binding_statement)
        else:
            binding = binding_type_parser(binding_statement)
            if binding:
                result["binding_type"] = binding

    if not result.get("title"):
        return None
    is_periodical = record.leader[7:8] == "s" or "issn" in result
    result["medium_type"] = periodical_medium_type if is_periodical else book_medium_type
    if default_target_audience is not None:
        result["target_audience"] = default_target_audience
    return result or None


def parse_marc21_iso2709(
    record: bytes,
    *,
    encoding: Optional[str] = None,
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: Optional[str] = None,
    strict_length: bool = True,
    binding_type_parser: Callable[[str], Optional[str]] | None = None,
    illustration_detector: Callable[[str], bool] | None = None,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[CatalogRecord]:
    """Parse and normalize one MARC 21 bibliographic ISO 2709 record."""
    try:
        parsed = parse_iso2709_record(record, encoding=encoding, strict_length=strict_length)
    except MARCRecordError as exc:
        raise MARC21RecordError(str(exc)) from exc
    return map_marc21_bibliographic_record(
        parsed,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=binding_type_parser,
        illustration_detector=illustration_detector,
        text_normalizer=text_normalizer,
    )


MARC21_PROFILE = Z3950Profile(
    name="marc21-bibliographic",
    protocol_label="z3950-marc21",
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
