"""Convert Koha MARCXML or ISO 2709 exports to canonical Dublin Core CSV."""

import csv
import io
import re
from xml.etree import ElementTree

from marc_records import (
    ISO2709Record,
    map_marc21_bibliographic_record,
    map_unimarc_bibliographic_record,
    parse_iso2709_record,
    parse_marcxml_record,
)

from src.shared.constants import BindingType, TargetAudience

from .bibliopuce_to_dublin_core import DC_COLUMNS, normalize_isbn

_RECORD_END = b"\x1d"
_KNOWN_LEVELS = frozenset(
    {"cp", "ce1", "ce2", "cm1", "cm2", "6e", "5e", "4e", "3e", "lycée", "adulte"}
)
_SCHOOL_LEVEL_RANGE = re.compile(
    r"^(?:cp|ce[12]|cm[12]|[3-6]e)(?:[-–](?:cp|ce[12]|cm[12]|[3-6]e))?$",
    re.IGNORECASE,
)
_FUNDING_NOTE_PREFIX = "Funding source:"
_TARGET_AUDIENCE_ALIASES = {
    "child": TargetAudience.CHILD.value,
    "children": TargetAudience.CHILD.value,
    "juvenile": TargetAudience.CHILD.value,
    "youth": TargetAudience.YOUTH.value,
    "young adult": TargetAudience.YOUTH.value,
    "adolescent": TargetAudience.YOUTH.value,
    "adult": TargetAudience.ADULT.value,
    "adults": TargetAudience.ADULT.value,
}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _is_marcxml_record(element: ElementTree.Element) -> bool:
    return _local_name(element.tag) == "record" and any(
        _local_name(child.tag) in {"leader", "controlfield", "datafield"} for child in element
    )


def _parse_marcxml_records(content: bytes) -> list[ISO2709Record]:
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid Koha MARCXML export") from exc

    records = [
        parsed
        for element in root.iter()
        if _is_marcxml_record(element)
        if (parsed := parse_marcxml_record(element)) is not None
    ]
    if not records:
        raise ValueError("Koha MARCXML export contains no MARC records")
    return records


def _parse_iso2709_records(content: bytes) -> list[ISO2709Record]:
    if not content.rstrip(b" \t\r\n").endswith(_RECORD_END):
        raise ValueError("Koha MARC export must contain ISO 2709 records")

    records = []
    for chunk in content.split(_RECORD_END):
        if not chunk.strip():
            continue
        records.append(parse_iso2709_record(chunk.lstrip(b" \t\r\n") + _RECORD_END))
    if not records:
        raise ValueError("Koha MARC export contains no ISO 2709 records")
    return records


def _detect_flavour(record: ISO2709Record) -> str:
    has_marc21_items = any(field.tag == "952" for field in record.fields)
    has_unimarc_items = any(field.tag == "995" for field in record.fields)
    if has_marc21_items and has_unimarc_items:
        raise ValueError("Koha record mixes MARC21 952 and UNIMARC 995 item fields")
    if has_marc21_items or record.first("245", "a"):
        return "marc21"
    if has_unimarc_items or record.first("200", "a"):
        return "unimarc"
    raise ValueError("Could not detect MARC21 or UNIMARC fields in Koha record")


def _values(record: ISO2709Record, tag: str, code: str) -> list[str]:
    return [value.strip() for value in record.values(tag, code) if value.strip()]


def _first(record: ISO2709Record, tag: str, code: str) -> str:
    return next(iter(_values(record, tag, code)), "")


def _known_unimarc_levels(record: ISO2709Record) -> tuple[str, str]:
    audiences = _values(record, "333", "a")
    levels = [
        audience
        for audience in audiences
        if audience.casefold() in _KNOWN_LEVELS or _SCHOOL_LEVEL_RANGE.fullmatch(audience)
    ]
    remaining = [audience for audience in audiences if audience not in levels]
    return "|".join(levels), _target_audience(remaining)


def _target_audience(values: list[str]) -> str:
    return next(
        (
            _TARGET_AUDIENCE_ALIASES[value.casefold()]
            for value in values
            if value.casefold() in _TARGET_AUDIENCE_ALIASES
        ),
        "",
    )


def _binding_type(value: str) -> str:
    normalized = value.casefold().strip()
    if normalized in {"hardcover", "hard cover", "hardback"}:
        return BindingType.HARDCOVER.value
    if normalized in {"paperback", "softcover", "soft cover", "broché"}:
        return BindingType.PAPERBACK.value
    if "spiral" in normalized:
        return BindingType.SPIRAL.value
    if normalized == "other":
        return BindingType.OTHER.value
    return ""


def _funding_source(note: str) -> str:
    if note.casefold().startswith(_FUNDING_NOTE_PREFIX.casefold()):
        return note[len(_FUNDING_NOTE_PREFIX) :].strip()
    return ""


def _record_rows(record: ISO2709Record) -> list[dict[str, str]]:
    flavour = _detect_flavour(record)
    if flavour == "marc21":
        mapped = map_marc21_bibliographic_record(
            record,
            book_medium_type="Livre",
            periodical_medium_type="Périodique",
        )
        item_tag, barcode_code, call_number_code = "952", "p", "o"
        shelf_code, acquisition_code, loanable_code, note_code = "c", "d", "7", "x"
        medium_type = _first(record, "655", "a")
        level_values = [
            value.strip()
            for field in record.fields
            if field.tag == "521" and field.indicators.startswith("0")
            for value in field.subfields.get("a", [])
            if value.strip()
        ]
        target_audience_values = [
            value.strip()
            for field in record.fields
            if field.tag == "521" and not field.indicators.startswith("0")
            for value in field.subfields.get("a", [])
            if value.strip()
        ]
        target_audience = _target_audience(target_audience_values)
        level = "|".join(level_values)
        binding_type = _binding_type(_first(record, "563", "a"))
    else:
        mapped = map_unimarc_bibliographic_record(
            record,
            book_medium_type="Livre",
            periodical_medium_type="Périodique",
        )
        item_tag, barcode_code, call_number_code = "995", "f", "k"
        shelf_code, acquisition_code, loanable_code, note_code = "e", "5", "o", "z"
        medium_type = _first(record, "608", "a")
        level, target_audience = _known_unimarc_levels(record)
        binding_type = _binding_type(_first(record, "300", "a"))

    if not mapped:
        raise ValueError(f"{flavour} Koha record has no bibliographic title")
    keywords = mapped.get("keywords", [])
    if flavour == "marc21" and _first(record, "655", "2").casefold() == "local":
        keywords = [keyword for keyword in keywords if keyword != medium_type]
    identifier = (
        f"issn:{mapped['issn']}"
        if mapped.get("issn")
        else normalize_isbn(str(mapped["isbn"])) if mapped.get("isbn") else ""
    )
    base = {
        "dc.identifier": identifier,
        "dc.title": str(mapped.get("title", "")),
        "dc.subtitle": str(mapped.get("subtitle", "")),
        "dc.creator": "|".join(mapped.get("authors", [])),
        "dc.contributor": "|".join(mapped.get("illustrators", [])),
        "dc.publisher": str(mapped.get("publisher", "")),
        "dc.date": str(mapped.get("publication_year", "")),
        "dc.type": medium_type or str(mapped.get("medium_type", "")),
        "dc.format": str(mapped.get("physical_size", "")),
        "dc.subject": "|".join(keywords),
        "dc.description": str(mapped.get("description", "")),
        "dc.language": str(mapped.get("language", "")),
        "dc.coverage": str(mapped.get("marc_country_code", "")),
        "bcd.level": level,
        "bcd.targetAudience": target_audience,
        "bcd.collection": str(mapped.get("collection", "")),
        "bcd.seriesNumber": str(mapped.get("series_number", "")),
        "bcd.bindingType": binding_type,
        "bcd.deweyNumber": str(mapped.get("dewey_number", "")),
        "bcd.dimensions": str(mapped.get("dimensions", "")),
        "bcd.physicalSize": str(mapped.get("physical_size", "")),
    }

    item_fields = [field for field in record.fields if field.tag == item_tag]
    if not item_fields:
        item_fields = [None]

    rows = []
    for item in item_fields:
        row = dict(base)
        if item is not None:
            row["bcd.barcode"] = next(iter(item.subfields.get(barcode_code, [])), "").strip()
            row["bcd.callNumber"] = next(iter(item.subfields.get(call_number_code, [])), "").strip()
            row["bcd.shelf"] = next(iter(item.subfields.get(shelf_code, [])), "").strip()
            row["bcd.acquired"] = next(iter(item.subfields.get(acquisition_code, [])), "").strip()
            not_for_loan = next(iter(item.subfields.get(loanable_code, [])), "").strip()
            row["dc.rights"] = "Not loanable" if not_for_loan not in {"", "0"} else "Loanable"
            note = next(iter(item.subfields.get(note_code, [])), "").strip()
            row["bcd.fundingSource"] = _funding_source(note)
        rows.append(row)
    return rows


def convert(content: bytes) -> str:
    """Convert Koha MARC21/UNIMARC MARCXML or ISO 2709 to canonical CSV."""
    if not content or not content.strip():
        raise ValueError("Koha MARC export is empty")
    if content.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
        records = _parse_marcxml_records(content)
    else:
        records = _parse_iso2709_records(content)

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=DC_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        for row in _record_rows(record):
            writer.writerow(row)
    return output.getvalue()
