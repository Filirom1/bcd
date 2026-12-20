"""Import Service

Shared constants and utilities for import operations.
"""

import re
from typing import Optional

_ISSN_RE = re.compile(r"^\d{4}-\d{3}[\dX]$", re.IGNORECASE)


class DublinCoreColumns:
    """Canonical Dublin Core and BCD CQL column names for catalog CSV."""

    TITLE = "dc.title"
    SUBTITLE = "dc.subtitle"
    IDENTIFIER = "dc.identifier"  # ISBN or ISSN, never an item barcode
    CREATOR = "dc.creator"  # Authors (pipe-separated)
    SUBJECT = "dc.subject"  # Keywords (pipe-separated)
    DESCRIPTION = "dc.description"
    PUBLISHER = "dc.publisher"
    CONTRIBUTOR = "dc.contributor"  # Illustrators (pipe-separated)
    DATE = "dc.date"  # Publication year (YYYY)
    TYPE = "dc.type"  # Medium type
    FORMAT = "dc.format"  # Physical format (e.g., "300 pages")
    LANGUAGE = "dc.language"  # ISO 639 code
    COVERAGE = "dc.coverage"  # Country code
    RIGHTS = "dc.rights"  # Loanable status
    LEVEL = "bcd.level"
    TARGET_AUDIENCE = "bcd.targetAudience"
    COLLECTION = "bcd.collection"
    SERIES_NUMBER = "bcd.seriesNumber"
    BINDING_TYPE = "bcd.bindingType"
    DEWEY_NUMBER = "bcd.deweyNumber"
    DIMENSIONS = "bcd.dimensions"
    PHYSICAL_SIZE = "bcd.physicalSize"
    BARCODE = "bcd.barcode"
    SHELF_LOCATION = "bcd.shelf"
    CALL_NUMBER = "bcd.callNumber"
    ACQUISITION_DATE = "bcd.acquired"
    FUNDING_SOURCE = "bcd.fundingSource"


class ImportResult:
    """Results from an import operation."""

    def __init__(self):
        self.records_created = 0
        self.items_created = 0
        self.records_skipped = 0
        self.items_skipped = 0
        self.errors = []
        self.warnings = []

    def add_error(self, row_num: int, error: str):
        """Add an error to the results."""
        self.errors.append({"row": row_num, "error": error})

    def add_warning(self, row_num: int, code: str):
        """Add a non-blocking import warning."""
        self.warnings.append({"row": row_num, "code": code})

    def to_dict(self):
        """Convert to dictionary."""
        return {
            "records_created": self.records_created,
            "items_created": self.items_created,
            "records_skipped": self.records_skipped,
            "items_skipped": self.items_skipped,
            "errors": self.errors,
            "warnings": self.warnings,
            "total_rows": self.records_created + self.records_skipped,
        }


def _normalize_isbn(isbn: str) -> Optional[str]:
    """
    Normalize an ISBN or ISSN, returning it with the appropriate prefix.

    Returns:
        - ``isbn:NNNN`` for ISBN-10 / ISBN-13
        - ``issn:NNNN-NNNX`` for ISSN (with hyphen preserved)
        - ``None`` for invalid / empty input

    Examples:
        "978-2-07-061275-8"  → "isbn:9782070612758"
        "1163-7706"          → "issn:1163-7706"
        "issn:1163-7706"     → "issn:1163-7706"
        "isbn:9782070612758" → "isbn:9782070612758"
        "11637706"           → None  (8 digits without hyphen: not valid ISSN or ISBN)
    """
    if not isbn or isbn.strip() == "":
        return None

    normalized = isbn.strip()

    # Explicit issn: prefix
    if normalized.lower().startswith("issn:"):
        bare = normalized[5:]
        if _ISSN_RE.match(bare):
            return f"issn:{bare.upper()}"
        return None

    # Bare ISSN format NNNN-NNNX (check BEFORE stripping hyphens)
    if _ISSN_RE.match(normalized):
        return f"issn:{normalized.upper()}"

    # ISBN path: strip isbn: prefix if present, then strip hyphens/spaces
    if normalized.lower().startswith("isbn:"):
        normalized = normalized[5:]
    normalized = normalized.replace("-", "").replace(" ", "").strip()

    if len(normalized) in [10, 13]:
        return f"isbn:{normalized}"

    return None
