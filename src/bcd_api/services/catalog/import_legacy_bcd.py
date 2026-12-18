"""Importer for older CSV exports produced by BCD."""

import csv
import re
from io import StringIO

from sqlalchemy.orm import Session

from src.bcd_api.models.system_settings import SystemSettings

from .import_ import DublinCoreColumns, ImportResult
from .import_dc import import_dublin_core_csv

_LEGACY_COLUMNS = {
    "dc.source": DublinCoreColumns.COLLECTION,
    "dc.relation": DublinCoreColumns.SERIES_NUMBER,
    "item.id": DublinCoreColumns.BARCODE,
    "item.callNumber": DublinCoreColumns.CALL_NUMBER,
    "item.acquisitionDate": DublinCoreColumns.ACQUISITION_DATE,
    "item.fundingSource": DublinCoreColumns.FUNDING_SOURCE,
}
_DEFAULT_LEVELS = "CP, CE1, CE2, CM1, CM2, 6e, 5e, 4e, 3e, Lycée, Adulte"


def _configured_levels(db: Session) -> frozenset[str]:
    settings = db.query(SystemSettings).first()
    raw_levels = (
        settings.catalog_levels
        if settings is not None and settings.catalog_levels is not None
        else _DEFAULT_LEVELS
    )
    return frozenset(
        value.strip().casefold() for value in next(csv.reader([raw_levels]), []) if value.strip()
    )


def _is_legacy_level(value: str, configured_levels: frozenset[str]) -> bool:
    stripped = value.strip()
    if stripped.casefold() not in configured_levels:
        return False
    if re.fullmatch(r"[A-Z]{2}", stripped) and stripped != "CP":
        return False
    return True


def import_legacy_bcd_csv(db: Session, csv_content: str) -> ImportResult:
    """Convert an older BCD export to canonical columns, then import it."""
    header_line = csv_content.partition("\n")[0]
    try:
        delimiter = csv.Sniffer().sniff(header_line, delimiters=",;").delimiter
    except csv.Error as exc:
        raise ValueError("Could not detect CSV delimiter in legacy BCD export") from exc

    reader = csv.reader(StringIO(csv_content), delimiter=delimiter)
    try:
        source_headers = [header.strip() for header in next(reader)]
    except StopIteration as exc:
        raise ValueError("Legacy BCD CSV is empty") from exc

    has_canonical_level = DublinCoreColumns.LEVEL in source_headers
    targets_by_source: list[tuple[str, ...]] = []
    for header in source_headers:
        if header == DublinCoreColumns.COVERAGE and not has_canonical_level:
            targets_by_source.append((DublinCoreColumns.COVERAGE, DublinCoreColumns.LEVEL))
        else:
            targets_by_source.append((_LEGACY_COLUMNS.get(header, header),))

    target_headers = [target for targets in targets_by_source for target in targets]
    named_headers = [header for header in target_headers if header]
    if len(named_headers) != len(set(named_headers)):
        raise ValueError("Legacy BCD columns map to duplicate canonical catalog columns")

    configured_levels = _configured_levels(db)
    converted = StringIO(newline="")
    writer = csv.writer(converted, delimiter=delimiter)
    writer.writerow(target_headers)

    for row in reader:
        converted_row: list[str] = []
        for index, targets in enumerate(targets_by_source):
            value = row[index] if index < len(row) else ""
            if len(targets) == 2:
                is_level = _is_legacy_level(value, configured_levels)
                converted_row.extend((value if not is_level else "", value if is_level else ""))
            else:
                converted_row.append(value)
        if len(row) > len(source_headers):
            converted_row.extend(row[len(source_headers) :])
        writer.writerow(converted_row)

    return import_dublin_core_csv(db, converted.getvalue())
