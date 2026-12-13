"""UNIMARC bibliographic and authority ISO 2709/MarcXchange readers."""

import re
from collections.abc import Callable, Iterable
from typing import Optional
from xml.etree import ElementTree as ET

from .identifiers import extract_isbns
from .marc import (
    ISO2709Record,
    MARCField,
    MARCRecordError,
    MARCSubfields,
    TextNormalizer,
    _field_text_first,
    _record_text_first,
    _record_text_values,
    format_personal_name,
    map_authority_record,
    normalize_call_number,
    normalize_iso639_2,
    parse_iso2709_record,
    parse_page_count,
)
from .records import CatalogRecord

UNIMARC_RECORD_SYNTAX_OID = "1.2.840.10003.5.1"

_SRW_NS = "http://www.loc.gov/zing/srw/"
_MXC_NS = "info:lc/xmlns/marcxchange-v2"
_UNIMARC_AUTHORITY_HEADING_TAGS = frozenset(
    {"200", "210", "215", "216", "220", "230", "240", "250", "280"}
)


class UNIMARCRecordError(MARCRecordError):
    """Malformed or undecodable UNIMARC bibliographic/authority record."""


def iso2709_to_marcxchange_xml(
    record: bytes, *, encoding: str = "utf-8", strict_length: bool = True
) -> bytes:
    """Convert one ISO 2709 record to an SRW MarcXchange response document."""
    try:
        parsed = parse_iso2709_record(record, encoding=encoding, strict_length=strict_length)
    except MARCRecordError as exc:
        raise UNIMARCRecordError(str(exc)) from exc

    marc = ET.Element(f"{{{_MXC_NS}}}record")
    ET.SubElement(marc, f"{{{_MXC_NS}}}leader").text = parsed.leader
    for field in parsed.fields:
        if field.tag < "010":
            value = next(iter(field.subfields.get("_", [])), "")
            ET.SubElement(marc, f"{{{_MXC_NS}}}controlfield", tag=field.tag).text = value
            continue
        if len(field.indicators) < 2:
            raise UNIMARCRecordError(f"Invalid indicators in ISO 2709 field {field.tag}")
        datafield = ET.SubElement(
            marc,
            f"{{{_MXC_NS}}}datafield",
            tag=field.tag,
            ind1=field.indicators[0],
            ind2=field.indicators[1],
        )
        for code, value in field.subfields.entries:
            ET.SubElement(datafield, f"{{{_MXC_NS}}}subfield", code=code).text = value

    root = ET.Element(f"{{{_SRW_NS}}}searchRetrieveResponse")
    ET.SubElement(root, f"{{{_SRW_NS}}}numberOfRecords").text = "1"
    records = ET.SubElement(root, f"{{{_SRW_NS}}}records")
    wrapper = ET.SubElement(records, f"{{{_SRW_NS}}}record")
    data = ET.SubElement(wrapper, f"{{{_SRW_NS}}}recordData")
    data.append(marc)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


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
) -> Optional[CatalogRecord]:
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
    if binding_statement and binding_type_parser is not None:
        binding_type = binding_type_parser(binding_statement)
        if binding_type:
            result["binding_type"] = binding_type
    issn = first("011", "a")
    if issn:
        result["issn"] = issn
        result["medium_type"] = periodical_medium_type

    language = first("101", "a")
    if language:
        result["language"] = normalize_iso639_2(language)
    country = first("102", "a")
    if country:
        result["country_code"] = country

    title = first("200", "a")
    if title:
        result["title"] = title
    subtitle = first("200", "e")
    if subtitle:
        result["subtitle"] = subtitle

    author_statement = first("200", "f")
    author_from_statement = (
        author_statement_parser(author_statement)
        if author_statement and author_statement_parser is not None
        else None
    )
    illustrator_statement = first("200", "g")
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
        if field.tag not in {"700", "701"}:
            continue
        surname = _field_text_first(field, "a", text_normalizer)
        forename = _field_text_first(field, "b", text_normalizer)
        author = format_personal_name(surname, forename)
        if author:
            authors.append(author)
    if not authors and author_from_statement:
        authors.append(author_from_statement)
    if authors:
        result["authors"] = authors

    illustrators = []
    for field in record.fields:
        if field.tag != "702":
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
) -> CatalogRecord | None:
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
) -> Optional[CatalogRecord]:
    """Map one SRW/MarcXchange UNIMARC record or an existing XML tree.

    An empty result set or response without a record returns ``None``. Malformed
    XML raises `UNIMARCRecordError` instead of being hidden as an empty result.
    """
    if isinstance(xml_content, (bytes, bytearray)):
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError as exc:
            raise UNIMARCRecordError("Malformed UNIMARC XML") from exc
    else:
        root = xml_content

    total_text = root.findtext(f".//{{{_SRW_NS}}}numberOfRecords")
    if total_text is not None:
        try:
            if int(total_text) == 0:
                return None
        except ValueError as exc:
            raise UNIMARCRecordError("Invalid UNIMARC record count") from exc
    if root.tag == f"{{{_MXC_NS}}}record":
        marc_record = root
    else:
        marc_record = root.find(f".//{{{_MXC_NS}}}record")
    if marc_record is None:
        return None

    fields = []
    for element in marc_record:
        tag = element.get("tag", "")
        if element.tag == f"{{{_MXC_NS}}}controlfield":
            fields.append(
                MARCField(
                    tag=tag,
                    indicators="",
                    subfields=MARCSubfields((("_", element.text or ""),)),
                )
            )
        elif element.tag == f"{{{_MXC_NS}}}datafield":
            subfields = []
            for subfield in element.findall(f"{{{_MXC_NS}}}subfield"):
                code = subfield.get("code", "")
                value = (subfield.text or "").strip()
                if code and value:
                    subfields.append((code, value))
            fields.append(
                MARCField(
                    tag=tag,
                    indicators=element.get("ind1", " ") + element.get("ind2", " "),
                    subfields=MARCSubfields(tuple(subfields)),
                )
            )
    return map_unimarc_bibliographic_record(
        ISO2709Record(leader="", fields=tuple(fields)),
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=binding_type_parser,
        author_statement_parser=author_statement_parser,
        illustrator_statement_parser=illustrator_statement_parser,
        illustration_detector=illustration_detector,
        text_normalizer=text_normalizer,
    )


def parse_unimarc_authority_iso2709(
    record: bytes,
    *,
    encoding: str = "utf-8",
    preferred_tags: Iterable[str] = _UNIMARC_AUTHORITY_HEADING_TAGS,
    strict_length: bool = True,
) -> CatalogRecord | None:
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
) -> CatalogRecord | None:
    """Map UNIMARC 2XX authority headings and 4XX variants."""
    return map_authority_record(record, preferred_tags=frozenset(preferred_tags))
