"""Catalog Export Service

Service for exporting catalog records to Dublin Core CSV format.
"""

import csv
import logging
from dataclasses import dataclass
from io import StringIO
from typing import List, Tuple

from sqlalchemy.orm import Session, joinedload

from src.bcd_api.core.config import settings
from src.bcd_api.core.exceptions import ExportFailedException, ExportTooLargeException
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.utils.serialization import deserialize_json_list

from ._validation import primary_item_barcode_prefix
from .import_ import DublinCoreColumns
from .marc_export import encode_marc21_record, encode_unimarc_record

logger = logging.getLogger(__name__)

# Export row limit to prevent memory issues and timeouts
MAX_EXPORT_ROWS = 10000


@dataclass(frozen=True)
class MarcExportWarning:
    record_id: int
    title: str
    reason: str


class ExportService:
    """Service for exporting catalog to CSV, MARC21, or UNIMARC."""

    def __init__(self, db: Session):
        """Initialize export service.

        Args:
            db: Database session
        """
        self.db = db
        system_settings = db.query(SystemSettings).first()
        self.item_barcode_prefix = primary_item_barcode_prefix(
            system_settings.item_barcode_prefix if system_settings else "."
        )

    def export_catalog_to_csv(self, record_ids: List[int] | None = None) -> Tuple[str, int, int]:
        """Export the entire catalog or selected records to Dublin Core CSV format.

        Strategy:
        1. Query all bibliographic records with items (use joinedload to avoid N+1)
        2. For each record with items, create one CSV row per item
        3. For records without items, create one row with empty item fields
        4. Stream CSV generation to avoid building entire file in memory

        Returns:
            Tuple of (csv_content: str, record_count: int, item_count: int)

        Raises:
            ExportTooLargeException: If export exceeds MAX_EXPORT_ROWS
            ExportFailedException: If export operation fails
        """
        try:
            records = self._load_export_records(record_ids)

            # Generate CSV
            output = StringIO()
            writer = csv.DictWriter(
                output, fieldnames=self._get_csv_fieldnames(), quoting=csv.QUOTE_MINIMAL
            )

            writer.writeheader()

            record_count = 0
            item_count = 0

            for record in records:
                if record.items:
                    # Create one row per item
                    for item in record.items:
                        row = self._record_to_dict(record, item)
                        writer.writerow(row)
                        item_count += 1
                else:
                    # Create one row with empty item fields
                    row = self._record_to_dict(record, None)
                    writer.writerow(row)
                    item_count += 1

                record_count += 1

            csv_content = output.getvalue()
            logger.info(f"Export complete: {record_count} records, {item_count} rows")

            return csv_content, record_count, item_count

        except ExportTooLargeException:
            raise
        except Exception as e:
            logger.exception("Catalog export failed")
            raise ExportFailedException(
                reason=str(e), details={"error_type": type(e).__name__}
            ) from e

    def export_catalog_to_marc(
        self, record_ids: List[int] | None = None, format: str = "marc21"
    ) -> Tuple[bytes, int, int, list[MarcExportWarning]]:
        """Export bibliographic records and their copies as ISO 2709 MARC."""
        try:
            records = self._load_export_records(record_ids)

            if format == "marc21":
                encoder = encode_marc21_record
            elif format == "unimarc":
                encoder = encode_unimarc_record
            else:
                raise ValueError(f"Unsupported MARC export format: {format}")

            chunks = []
            skipped_records = []
            item_count = 0
            for record in records:
                try:
                    chunk = encoder(
                        record,
                        record.items,
                        self.item_barcode_prefix,
                        branch_code=settings.koha_export_branch_code,
                        default_item_type=settings.koha_export_default_item_type,
                        item_type_map=settings.koha_export_item_type_map,
                    )
                except ValueError as exc:
                    issue = MarcExportWarning(record.id, record.title, str(exc))
                    skipped_records.append(issue)
                    logger.warning(
                        "Skipping invalid MARC record ID=%s title=%r: %s",
                        issue.record_id,
                        issue.title,
                        issue.reason,
                    )
                    continue
                chunks.append(chunk)
                item_count += len(record.items)

            logger.info(
                "MARC export complete (%s): %s records, %s items, %s skipped",
                format,
                len(chunks),
                item_count,
                len(skipped_records),
            )
            return b"".join(chunks), len(chunks), item_count, skipped_records
        except ExportFailedException:
            raise
        except ExportTooLargeException:
            raise
        except Exception as e:
            logger.exception("Catalog MARC export failed")
            raise ExportFailedException(
                reason=str(e), details={"error_type": type(e).__name__}
            ) from e

    def _load_export_records(self, record_ids: List[int] | None) -> list[BibliographicRecord]:
        """Load catalog records and enforce the shared export row limit."""
        query = self.db.query(BibliographicRecord).options(joinedload(BibliographicRecord.items))
        if record_ids is not None:
            query = query.filter(BibliographicRecord.id.in_(set(record_ids)))
        records = query.all()
        row_count = sum(len(record.items) if record.items else 1 for record in records)
        if row_count > MAX_EXPORT_ROWS:
            raise ExportTooLargeException(record_count=row_count, limit=MAX_EXPORT_ROWS)
        return records

    def _get_csv_fieldnames(self) -> List[str]:
        """Return canonical Dublin Core and BCD CQL metadata columns."""
        return [
            DublinCoreColumns.TITLE,
            DublinCoreColumns.SUBTITLE,
            DublinCoreColumns.IDENTIFIER,
            DublinCoreColumns.CREATOR,
            DublinCoreColumns.SUBJECT,
            DublinCoreColumns.DESCRIPTION,
            DublinCoreColumns.PUBLISHER,
            DublinCoreColumns.CONTRIBUTOR,
            DublinCoreColumns.DATE,
            DublinCoreColumns.TYPE,
            DublinCoreColumns.FORMAT,
            DublinCoreColumns.LANGUAGE,
            DublinCoreColumns.COVERAGE,
            DublinCoreColumns.RIGHTS,
            DublinCoreColumns.LEVEL,
            DublinCoreColumns.TARGET_AUDIENCE,
            DublinCoreColumns.COLLECTION,
            DublinCoreColumns.SERIES_NUMBER,
            DublinCoreColumns.BINDING_TYPE,
            DublinCoreColumns.DEWEY_NUMBER,
            DublinCoreColumns.DIMENSIONS,
            DublinCoreColumns.PHYSICAL_SIZE,
            DublinCoreColumns.BARCODE,
            DublinCoreColumns.SHELF_LOCATION,
            DublinCoreColumns.CALL_NUMBER,
            DublinCoreColumns.ACQUISITION_DATE,
            DublinCoreColumns.FUNDING_SOURCE,
        ]

    def _record_to_dict(self, record: BibliographicRecord, item: Item = None) -> dict:
        """Convert bibliographic record and optional item to flat CSV dict.

        Args:
            record: Bibliographic record
            item: Item (optional)

        Returns:
            Dictionary mapping CSV fieldnames to values
        """
        # Parse authors (JSON list in DB -> pipe-separated)
        creators = self._deserialize_list_to_pipe(record.authors)

        # Parse illustrators (JSON list in DB -> pipe-separated)
        contributors = self._deserialize_list_to_pipe(record.illustrators)

        # Parse keywords (JSON list in DB -> pipe-separated)
        subjects = self._deserialize_list_to_pipe(record.keywords)

        # Format publication date (year)
        date_str = str(record.publication_year) if record.publication_year else ""

        # Map medium type back to Dublin Core type
        # For simple mapping (reverse of import)
        dc_type = record.medium_type or ""

        # Format format (page count + "pages" suffix)
        format_str = self._format_page_count(record.page_count)

        # Format rights (loanable boolean -> Loanable/Not loanable)
        rights_str = ""
        if item:
            rights_str = self._format_loanable(item.loanable)

        # Base record fields
        row = {
            DublinCoreColumns.TITLE: record.title or "",
            DublinCoreColumns.SUBTITLE: record.subtitle or "",
            DublinCoreColumns.IDENTIFIER: self._format_isbn(record.isbn),
            DublinCoreColumns.CREATOR: creators,
            DublinCoreColumns.SUBJECT: subjects,
            DublinCoreColumns.DESCRIPTION: record.description or "",
            DublinCoreColumns.PUBLISHER: record.publisher or "",
            DublinCoreColumns.CONTRIBUTOR: contributors,
            DublinCoreColumns.DATE: date_str,
            DublinCoreColumns.TYPE: dc_type,
            DublinCoreColumns.FORMAT: format_str,
            DublinCoreColumns.LANGUAGE: record.language or "",
            DublinCoreColumns.COVERAGE: record.country_code or "",
            DublinCoreColumns.RIGHTS: rights_str,
            DublinCoreColumns.LEVEL: record.level or "",
            DublinCoreColumns.TARGET_AUDIENCE: record.target_audience or "",
            DublinCoreColumns.COLLECTION: record.collection or "",
            DublinCoreColumns.SERIES_NUMBER: record.series_number or "",
            DublinCoreColumns.BINDING_TYPE: record.binding_type or "",
            DublinCoreColumns.DEWEY_NUMBER: record.dewey_number or "",
            DublinCoreColumns.DIMENSIONS: record.dimensions or "",
            DublinCoreColumns.PHYSICAL_SIZE: record.physical_size or "",
        }

        # Item fields
        if item:
            row.update(
                {
                    DublinCoreColumns.BARCODE: (
                        f"{self.item_barcode_prefix}{item.item_id}" if item.item_id else ""
                    ),
                    DublinCoreColumns.SHELF_LOCATION: item.shelf_location or "",
                    DublinCoreColumns.CALL_NUMBER: item.call_number or "",
                    DublinCoreColumns.ACQUISITION_DATE: (
                        item.acquisition_date.isoformat() if item.acquisition_date else ""
                    ),
                    DublinCoreColumns.FUNDING_SOURCE: item.funding_source or "",
                }
            )
        else:
            row.update(
                {
                    DublinCoreColumns.BARCODE: "",
                    DublinCoreColumns.SHELF_LOCATION: "",
                    DublinCoreColumns.CALL_NUMBER: "",
                    DublinCoreColumns.ACQUISITION_DATE: "",
                    DublinCoreColumns.FUNDING_SOURCE: "",
                }
            )

        return row

    def _deserialize_list_to_pipe(self, keywords_json: str) -> str:
        """Convert JSON serialized list to pipe-separated string.

        Args:
            keywords_json: JSON string representing list of strings

        Returns:
            Pipe-separated string or empty string
        """
        return deserialize_json_list(keywords_json, join_char="|") or ""

    def _format_isbn(self, isbn: str) -> str:
        """Format identifier for Dublin Core / CSV export.

        Values are already stored with prefix in the database.
        Returns the value as-is when already prefixed; adds ``isbn:`` prefix for
        legacy bare values (safety net for pre-migration data).

        Args:
            isbn: Identifier string

        Returns:
            Identifier with prefix (e.g., "isbn:9782070612758", "issn:1163-7706") or empty string
        """
        if not isbn:
            return ""
        if isbn.lower().startswith(("isbn:", "issn:")):
            return isbn  # already correctly prefixed
        return f"isbn:{isbn}"  # legacy bare value

    def _format_loanable(self, loanable: bool = None) -> str:
        """Convert boolean loanable to human-readable string.

        Args:
            loanable: Boolean indicating if item can be loaned

        Returns:
            "Loanable", "Not loanable", or empty string
        """
        if loanable is None:
            return ""

        return "Loanable" if loanable else "Not loanable"

    def _format_page_count(self, page_count: int) -> str:
        """Convert page count to Dublin Core format.

        Args:
            page_count: Number of pages

        Returns:
            Formatted string like "300 pages" or empty string
        """
        if not page_count:
            return ""

        return f"{page_count} pages"


def export_catalog_to_dublin_core_csv(db: Session) -> Tuple[str, int, int]:
    """Helper wrapper function to export catalog to Dublin Core CSV."""
    exporter = ExportService(db)
    return exporter.export_catalog_to_csv()
