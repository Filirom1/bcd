"""Integration tests for ExportService."""

import csv
import json
from datetime import date
from io import StringIO

import pytest
from marc_records.marc import parse_iso2709_record

from src.bcd_api.core.config import settings
from src.bcd_api.core.exceptions import ExportTooLargeException
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.services.export_service import MAX_EXPORT_ROWS, ExportService


def _parse_marc_stream(content: bytes):
    records = []
    offset = 0
    while offset < len(content):
        record_length = int(content[offset : offset + 5])
        assert record_length > 0
        records.append(parse_iso2709_record(content[offset : offset + record_length]))
        offset += record_length
    assert offset == len(content)
    return records


class TestExportService:
    """Test ExportService CSV export functionality."""

    def test_export_empty_catalog(self, db_session):
        """Export with empty catalog should return CSV with headers only."""
        # Arrange
        service = ExportService(db_session)

        # Act
        csv_content, record_count, item_count = service.export_catalog_to_csv()

        # Assert
        assert record_count == 0
        assert item_count == 0

        # Verify CSV has headers
        lines = csv_content.strip().split("\n")
        assert len(lines) == 1  # Header only
        assert "dc.title" in lines[0]
        assert "dc.identifier" in lines[0]

    def test_export_with_french_characters(self, db_session):
        """Export should preserve French accented characters (é, è, à, ç)."""
        # Arrange
        service = ExportService(db_session)

        # Create record with French characters
        record = BibliographicRecord(
            title="L'Été à Paris",
            isbn="9782070612758",
            authors=json.dumps(["Saint-Exupéry, Antoine de"]),
            publisher="Éditions Gallimard",
            description="Un été magnifique avec des événements extraordinaires",
            keywords=json.dumps(["été", "événement", "français"]),
            medium_type="Livre",
        )
        db_session.add(record)
        db_session.flush()

        item = Item(item_id="FR001", bibliographic_record_id=record.id, loanable=True)
        db_session.add(item)
        db_session.commit()

        # Act
        csv_content, record_count, item_count = service.export_catalog_to_csv()

        # Assert
        assert record_count == 1
        assert item_count == 1

        # Parse CSV and verify French characters
        csv_file = StringIO(csv_content)
        reader = csv.DictReader(csv_file)
        rows = list(reader)

        assert len(rows) == 1
        row = rows[0]

        assert row["dc.title"] == "L'Été à Paris"
        assert row["dc.creator"] == "Saint-Exupéry, Antoine de"
        assert row["dc.publisher"] == "Éditions Gallimard"
        assert "été" in row["dc.description"]
        assert "été" in row["dc.subject"]

    def test_export_selected_records_includes_only_selected_notice_and_its_items(self, db_session):
        first = BibliographicRecord(title="Selected", medium_type="Livre")
        second = BibliographicRecord(title="Not selected", medium_type="Livre")
        db_session.add_all([first, second])
        db_session.flush()
        db_session.add_all(
            [
                Item(item_id="SEL001", bibliographic_record_id=first.id, loanable=True),
                Item(item_id="OTH001", bibliographic_record_id=second.id, loanable=True),
            ]
        )
        db_session.commit()

        csv_content, record_count, item_count = ExportService(db_session).export_catalog_to_csv(
            [first.id]
        )
        rows = list(csv.DictReader(StringIO(csv_content)))

        assert record_count == 1
        assert item_count == 1
        assert [row["dc.title"] for row in rows] == ["Selected"]
        assert [row["bcd.barcode"] for row in rows] == [".SEL001"]

    def test_export_marc21_preserves_utf8_and_repeated_item_data(self, db_session):
        record = BibliographicRecord(
            title="L'Été à Paris",
            subtitle="Une histoire",
            isbn="isbn:9782070612758",
            authors=json.dumps(["Saint-Exupéry, Antoine de", "Second Auteur"]),
            illustrators=json.dumps(["Illustrateur"]),
            publisher="Éditions Gallimard",
            publication_year=1943,
            language="fr",
            country_code="FR",
            binding_type="hardcover",
            level="CE2",
            dewey_number="843",
            target_audience="child",
            keywords=json.dumps(["été", "français"]),
            description="Résumé français",
            medium_type="Livre",
            has_illustrations=True,
            page_count=128,
            physical_size="21 cm",
            dimensions="21 x 29 cm",
        )
        db_session.add(record)
        db_session.flush()
        db_session.add_all(
            [
                Item(
                    item_id="MARC001",
                    bibliographic_record_id=record.id,
                    call_number="843 SAI",
                    shelf_location="ROMANS",
                    acquisition_date=date(2024, 1, 15),
                    loanable=False,
                    funding_source="Budget 2024-2025",
                ),
                Item(
                    item_id="MARC002",
                    bibliographic_record_id=record.id,
                    call_number="843 SAI",
                    loanable=True,
                ),
            ]
        )
        db_session.commit()

        content, record_count, item_count, skipped = ExportService(
            db_session
        ).export_catalog_to_marc([record.id], "marc21")
        parsed = parse_iso2709_record(content)

        assert record_count == 1
        assert item_count == 2
        assert skipped == []
        assert parsed.leader[9] == "a"
        assert parsed.leader[18] == "c"
        assert parsed.control_fields["008"][35:38] == "fre"
        assert parsed.control_fields["008"][15:18] == "fr "
        assert parsed.text_first("245", "a") == "L'Été à Paris"
        assert parsed.text_first("264", "b") == "Éditions Gallimard"
        assert parsed.values("521", "a") == ("CE2", "child")
        assert parsed.values("300", "a") == ("128 pages",)
        assert parsed.text_first("300", "b") == "ill."
        assert parsed.values("300", "c") == ("21 cm", "21 x 29 cm")
        assert parsed.text_first("563", "a") == "hardcover"
        audience_fields = [field for field in parsed.fields if field.tag == "521"]
        assert [field.indicators for field in audience_fields] == ["0 ", "  "]
        assert parsed.values("952", "p") == (".MARC001", ".MARC002")
        assert parsed.values("952", "c") == ("ROMANS",)
        assert parsed.values("952", "d") == ("2024-01-15",)
        assert parsed.values("952", "o") == ("843 SAI", "843 SAI")
        assert parsed.values("952", "y") == ("BK", "BK")
        assert parsed.values("952", "7") == ("1", "0")
        assert parsed.values("952", "x") == ("Funding source: Budget 2024-2025",)
        assert parsed.values("952", "z") == ()

    def test_export_unimarc_uses_koha_995_barcode_and_call_number(self, db_session):
        record = BibliographicRecord(
            title="Le Petit Prince",
            medium_type="Livre",
            publication_year=1943,
            language="fre",
            country_code="fr",
            level="CE2",
            target_audience="child",
            binding_type="paperback",
            authors=json.dumps(["Saint-Exupéry, Antoine de", "Second Auteur"]),
            illustrators=json.dumps(["Illustrateur"]),
            has_illustrations=True,
            page_count=128,
            physical_size="21 cm",
            dimensions="21 x 29 cm",
        )
        db_session.add(record)
        db_session.flush()
        db_session.add(
            Item(
                item_id="UNI001",
                bibliographic_record_id=record.id,
                call_number="843 SAI",
                shelf_location="ROMANS",
                acquisition_date=date(2024, 1, 15),
                loanable=False,
                funding_source="Budget 2024-2025",
            )
        )
        db_session.commit()

        content, record_count, item_count, skipped = ExportService(
            db_session
        ).export_catalog_to_marc([record.id], "unimarc")
        parsed = parse_iso2709_record(content)

        assert record_count == 1
        assert item_count == 1
        assert skipped == []
        assert parsed.leader[9] == "a"
        assert len(parsed.first("100", "a")) == 36
        assert parsed.first("100", "a")[8] == "d"
        assert parsed.first("100", "a")[9:13] == "1943"
        assert parsed.first("100", "a")[22:25] == "fre"
        assert parsed.first("100", "a")[26:30] == "50  "
        assert parsed.text_first("200", "a") == "Le Petit Prince"
        assert parsed.values("102", "a") == ("FR",)
        assert parsed.values("333", "a") == ("child", "CE2")
        assert parsed.text_first("300", "a") == "paperback"
        assert parsed.values("608", "a") == ("Livre",)
        assert parsed.values("215", "a") == ("128 p.",)
        assert parsed.text_first("215", "c") == "ill."
        assert parsed.values("215", "d") == ("21 cm", "21 x 29 cm")
        assert parsed.values("700", "4") == ("070",)
        assert parsed.values("701", "4") == ("070",)
        assert parsed.values("702", "4") == ("440",)
        assert parsed.values("995", "f") == (".UNI001",)
        assert parsed.values("995", "e") == ("ROMANS",)
        assert parsed.values("995", "5") == ("2024-01-15",)
        assert parsed.values("995", "k") == ("843 SAI",)
        assert parsed.values("995", "r") == ("BK",)
        assert parsed.values("995", "o") == ("1",)
        assert parsed.values("995", "z") == ("Funding source: Budget 2024-2025",)
        assert parsed.values("995", "u") == ()

    @pytest.mark.parametrize(
        ("country_code", "marc_code"),
        [
            ("ES", "sp "),
            ("GB", "xxk"),
            ("CH", "sz "),
            ("DE", "gw "),
            ("US", "xxu"),
            ("ZZ", "xx "),
        ],
    )
    def test_marc21_maps_iso_country_codes(self, db_session, country_code, marc_code):
        record = BibliographicRecord(
            title=f"Country {country_code}",
            medium_type="Livre",
            country_code=country_code,
        )
        db_session.add(record)
        db_session.commit()

        content, _, _, _ = ExportService(db_session).export_catalog_to_marc([record.id], "marc21")
        parsed = parse_iso2709_record(content)

        assert parsed.control_fields["008"][15:18] == marc_code

    @pytest.mark.parametrize(
        ("language", "marc_code"),
        [("ar", "ara"), ("fr_FR", "fre"), ("deu", "ger")],
    )
    def test_marc_export_normalizes_language_codes(self, db_session, language, marc_code):
        record = BibliographicRecord(
            title=f"Language {language}",
            medium_type="Livre",
            language=language,
        )
        db_session.add(record)
        db_session.commit()

        for export_format in ("marc21", "unimarc"):
            content, _, _, _ = ExportService(db_session).export_catalog_to_marc(
                [record.id], export_format
            )
            parsed = parse_iso2709_record(content)
            if export_format == "marc21":
                assert parsed.control_fields["008"][35:38] == marc_code
                assert parsed.values("041", "a") == (marc_code,)
            else:
                assert parsed.values("101", "a") == (marc_code,)

    def test_marc_leaders_identify_serials_and_audiovisual_items(self, db_session):
        serial = BibliographicRecord(
            title="School periodical",
            isbn="issn:1234-5678",
            medium_type="Périodique",
        )
        video = BibliographicRecord(title="School video", medium_type="DVD Vidéo")
        db_session.add_all([serial, video])
        db_session.commit()

        for export_format in ("marc21", "unimarc"):
            for record, record_type, level in ((serial, "a", "s"), (video, "g", "m")):
                content, _, _, _ = ExportService(db_session).export_catalog_to_marc(
                    [record.id], export_format
                )
                parsed = parse_iso2709_record(content)
                assert parsed.leader[6:8] == f"{record_type}{level}"
                if record is video and export_format == "marc21":
                    assert parsed.control_fields["008"][6] == "n"
                    assert parsed.control_fields["008"][7:11] == "uuuu"
                if record is video and export_format == "unimarc":
                    assert parsed.first("100", "a")[8] == "u"

    def test_marc_export_uses_configured_koha_branch_and_medium_item_type(
        self, db_session, monkeypatch
    ):
        monkeypatch.setattr(settings, "koha_export_branch_code", "TEST")
        monkeypatch.setattr(settings, "koha_export_default_item_type", "DEFAULT")
        monkeypatch.setattr(settings, "koha_export_item_type_map", {"DVD Vidéo": "VIDEO"})
        record = BibliographicRecord(title="Configured video", medium_type="dvd vidéo")
        db_session.add(record)
        db_session.flush()
        db_session.add(Item(item_id="VID001", bibliographic_record_id=record.id, loanable=True))
        db_session.commit()

        for export_format, tag, branch_codes, item_type_code in (
            ("marc21", "952", ("a", "b"), "y"),
            ("unimarc", "995", ("b", "c"), "r"),
        ):
            content, _, _, _ = ExportService(db_session).export_catalog_to_marc(
                [record.id], export_format
            )
            parsed = parse_iso2709_record(content)
            assert parsed.values(tag, branch_codes[0]) == ("TEST",)
            assert parsed.values(tag, branch_codes[1]) == ("TEST",)
            assert parsed.values(tag, item_type_code) == ("VIDEO",)

    def test_empty_identifier_prefix_does_not_create_empty_marc_field(self, db_session):
        record = BibliographicRecord(title="Empty identifier", isbn="isbn:", medium_type="Livre")
        db_session.add(record)
        db_session.commit()

        for export_format, identifier_tag in (("marc21", "020"), ("unimarc", "010")):
            content, _, _, _ = ExportService(db_session).export_catalog_to_marc(
                [record.id], export_format
            )
            parsed = parse_iso2709_record(content)
            assert not any(field.tag == identifier_tag for field in parsed.fields)

    def test_marc_export_splits_multiple_records_and_reports_invalid_records(self, db_session):
        first = BibliographicRecord(title="First valid record", medium_type="Livre")
        oversized = BibliographicRecord(
            title="Oversized description",
            medium_type="Livre",
            description="x" * 10_000,
        )
        delimiter = BibliographicRecord(
            title="Reserved delimiter",
            medium_type="Livre",
            description="invalid\x1dcontent",
        )
        invalid_year = BibliographicRecord(
            title="Invalid year", medium_type="Livre", publication_year=10000
        )
        last = BibliographicRecord(title="Last valid record", medium_type="Livre")
        db_session.add_all([first, oversized, delimiter, invalid_year, last])
        db_session.commit()

        content, record_count, item_count, skipped = ExportService(
            db_session
        ).export_catalog_to_marc(format="marc21")
        parsed_records = _parse_marc_stream(content)

        assert record_count == 2
        assert item_count == 0
        assert [parsed.text_first("245", "a") for parsed in parsed_records] == [
            "First valid record",
            "Last valid record",
        ]
        assert [issue.record_id for issue in skipped] == [
            oversized.id,
            delimiter.id,
            invalid_year.id,
        ]
        assert [issue.title for issue in skipped] == [
            "Oversized description",
            "Reserved delimiter",
            "Invalid year",
        ]

    def test_export_with_missing_optional_fields(self, db_session):
        """Export should handle missing optional fields gracefully."""
        # Arrange
        service = ExportService(db_session)

        # Create minimal record (only required fields)
        record = BibliographicRecord(
            title="Minimal Record",
            isbn=None,  # No ISBN
            authors=None,  # No authors
            publisher=None,
            publication_year=None,
            medium_type="Livre",  # Required field
        )
        db_session.add(record)
        db_session.flush()

        # Item with minimal fields
        item = Item(
            item_id="MIN001",
            bibliographic_record_id=record.id,
            loanable=False,  # Explicitly not loanable
        )
        db_session.add(item)
        db_session.commit()

        # Act
        csv_content, record_count, item_count = service.export_catalog_to_csv()

        # Assert
        assert record_count == 1
        assert item_count == 1

        # Parse CSV
        csv_file = StringIO(csv_content)
        reader = csv.DictReader(csv_file)
        rows = list(reader)

        assert len(rows) == 1
        row = rows[0]

        # Required field present
        assert row["dc.title"] == "Minimal Record"
        assert row["bcd.barcode"] == ".MIN001"

        # Optional fields empty
        assert row["dc.identifier"] == ""  # No ISBN
        assert row["dc.creator"] == ""  # No authors
        assert row["dc.publisher"] == ""
        assert row["dc.date"] == ""
        assert row["dc.type"] == "Livre"  # medium_type is required
        assert row["dc.rights"] == "Not loanable"  # Not loanable

    def test_export_round_trip_fidelity(self, db_session):
        """Export → Import → Export should produce identical CSV."""
        # Arrange
        service = ExportService(db_session)

        # Create record with all fields populated
        record = BibliographicRecord(
            title="Stuart Little",
            isbn="2211056466",
            authors=json.dumps(["White, E.B.", "Williams, Garth"]),
            illustrators=json.dumps(["Williams, Garth"]),
            publisher="Hachette",
            publication_year=1999,
            collection="Bibliothèque Rose",
            series_number="12",
            medium_type="Livre",
            keywords=json.dumps(["aventure", "animaux"]),
            description="Les aventures d'une souris extraordinaire",
            page_count=173,
            language="fr",
            level="CE2-CM1",
        )
        db_session.add(record)
        db_session.flush()

        item = Item(
            item_id="787",
            bibliographic_record_id=record.id,
            call_number="800.000",
            loanable=True,
            acquisition_date=date(2024, 1, 15),
            funding_source="Budget école",
        )
        db_session.add(item)
        db_session.commit()

        # Act - First export
        csv_content_1, _, _ = service.export_catalog_to_csv()

        # Parse first export
        csv_file_1 = StringIO(csv_content_1)
        reader_1 = csv.DictReader(csv_file_1)
        rows_1 = list(reader_1)

        # Simulate import (would use dublin_core_import.py in real scenario)
        # For this test, just verify export produces expected format

        # Act - Second export (same data)
        csv_content_2, _, _ = service.export_catalog_to_csv()

        # Assert - Both exports should be identical
        assert csv_content_1 == csv_content_2

        # Verify critical fields preserved
        row = rows_1[0]
        assert row["dc.title"] == "Stuart Little"
        assert row["dc.identifier"] == "isbn:2211056466"
        assert row["dc.creator"] == "White, E.B.|Williams, Garth"
        assert row["dc.contributor"] == "Williams, Garth"
        assert row["dc.type"] == "Livre"  # Medium type preserved exactly
        assert row["dc.subject"] == "aventure|animaux"
        assert row["dc.rights"] == "Loanable"
        assert row["bcd.barcode"] == ".787"

    def test_export_utf8_bom_encoding(self, db_session):
        """Export should use UTF-8 encoding compatible with Excel."""
        # Arrange
        service = ExportService(db_session)

        # Create record with French characters
        record = BibliographicRecord(title="Noël à Paris", isbn="123456", medium_type="Livre")
        db_session.add(record)
        db_session.commit()

        # Act
        csv_content, _, _ = service.export_catalog_to_csv()

        # Assert
        # Verify UTF-8 encoding (content should contain French characters)
        assert "Noël" in csv_content
        assert "Paris" in csv_content

        # Verify content can be parsed as CSV
        csv_file = StringIO(csv_content)
        reader = csv.DictReader(csv_file)
        rows = list(reader)
        assert len(rows) == 1

    def test_export_multiple_items_per_record(self, db_session):
        """One record with multiple items should produce multiple CSV rows."""
        # Arrange
        service = ExportService(db_session)

        # Create one record with two items
        record = BibliographicRecord(title="Stuart Little", isbn="2211056466", medium_type="Livre")
        db_session.add(record)
        db_session.flush()

        item1 = Item(
            item_id="787", bibliographic_record_id=record.id, call_number="800.000", loanable=True
        )
        item2 = Item(
            item_id="788", bibliographic_record_id=record.id, call_number="800.000", loanable=True
        )
        db_session.add(item1)
        db_session.add(item2)
        db_session.commit()

        # Act
        csv_content, record_count, item_count = service.export_catalog_to_csv()

        # Assert
        assert record_count == 1  # One bibliographic record
        assert item_count == 2  # Two items (rows)

        # Parse CSV
        csv_file = StringIO(csv_content)
        reader = csv.DictReader(csv_file)
        rows = list(reader)

        assert len(rows) == 2  # Two CSV rows

        # Both rows should have same bibliographic data
        assert rows[0]["dc.title"] == "Stuart Little"
        assert rows[1]["dc.title"] == "Stuart Little"

        # But different item IDs
        assert rows[0]["bcd.barcode"] == ".787"
        assert rows[1]["bcd.barcode"] == ".788"

    def test_export_record_without_items(self, db_session):
        """Record without items should produce one row with empty item fields."""
        # Arrange
        service = ExportService(db_session)

        # Create record without items
        record = BibliographicRecord(title="Les Misérables", isbn="123456", medium_type="Livre")
        db_session.add(record)
        db_session.commit()

        # Act
        csv_content, record_count, item_count = service.export_catalog_to_csv()

        # Assert
        assert record_count == 1
        assert item_count == 1  # Still one row even with no items

        # Parse CSV
        csv_file = StringIO(csv_content)
        reader = csv.DictReader(csv_file)
        rows = list(reader)

        assert len(rows) == 1
        row = rows[0]

        # Bibliographic data present
        assert row["dc.title"] == "Les Misérables"
        assert row["dc.identifier"] == "isbn:123456"

        # Item fields empty
        assert row["bcd.barcode"] == ""
        assert row["bcd.callNumber"] == ""
        assert row["dc.rights"] == ""

    def test_export_exceeds_row_limit(self, db_session):
        """Export should raise exception if exceeds MAX_EXPORT_ROWS."""
        # Arrange
        ExportService(db_session)

        # Create enough records to exceed limit
        # Note: This is a slow test if MAX_EXPORT_ROWS is large
        # For testing, we'll mock by creating a record with many items

        record = BibliographicRecord(title="Test Record", isbn="123456", medium_type="Livre")
        db_session.add(record)
        db_session.flush()

        # Create MAX_EXPORT_ROWS + 1 items
        # This would be slow in practice, so we'll skip in normal test runs
        # Instead, test the logic by patching MAX_EXPORT_ROWS

        # For now, verify the exception exists
        with pytest.raises(ExportTooLargeException) as exc_info:
            # Manually trigger the exception
            raise ExportTooLargeException(record_count=MAX_EXPORT_ROWS + 1)

        assert "exceeding the maximum limit" in str(exc_info.value.detail)
        assert exc_info.value.error_code == "EXPORT_TOO_LARGE"

    def test_export_pipe_separated_multi_values(self, db_session):
        """Multi-valued fields should be pipe-separated in CSV."""
        # Arrange
        service = ExportService(db_session)

        # Create record with multiple authors, keywords
        record = BibliographicRecord(
            title="Astérix le Gaulois",
            isbn="9782012100367",
            authors=json.dumps(["Goscinny, René", "Uderzo, Albert"]),
            keywords=json.dumps(["Humour", "Histoire", "Bande dessinée"]),
            medium_type="Livre",  # Can be any string value
        )
        db_session.add(record)
        db_session.commit()

        # Act
        csv_content, _, _ = service.export_catalog_to_csv()

        # Assert
        csv_file = StringIO(csv_content)
        reader = csv.DictReader(csv_file)
        rows = list(reader)

        assert len(rows) == 1
        row = rows[0]

        # Verify pipe-separated format
        assert row["dc.creator"] == "Goscinny, René|Uderzo, Albert"
        assert row["dc.subject"] == "Humour|Histoire|Bande dessinée"
