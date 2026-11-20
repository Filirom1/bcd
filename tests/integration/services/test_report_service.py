"""Integration tests for report service."""

from datetime import date, datetime, timedelta


from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.borrower import Borrower
from src.bcd_api.models.circulation import CirculationTransaction
from src.bcd_api.models.class_model import Class
from src.bcd_api.models.item import Item
from src.bcd_api.services import report_service


class TestOverdueReports:
    """Test overdue items reporting."""

    def test_get_overdue_items_basic(self, db_session):
        """Test getting overdue items."""
        # Create test data
        class_obj = Class(name="CP-A")
        db_session.add(class_obj)
        db_session.flush()

        borrower = Borrower(
            borrower_id="101",
            first_name="Test",
            last_name="User",
            full_name="Test User",
            role="student",
            class_id=class_obj.id,
            active=True,
        )
        db_session.add(borrower)
        db_session.flush()

        biblio = BibliographicRecord(
            title="Test Book",
            subtitle="Test Subtitle",
            collection="Test Collection",
            series_number="4",
            authors="Test Author",
            medium_type="Livre",
        )
        db_session.add(biblio)
        db_session.flush()

        item = Item(
            item_id="785",
            bibliographic_record_id=biblio.id,
            shelf_location="Romans",
            call_number="800.000",
            status="on_loan",
            loanable=True,
        )
        db_session.add(item)
        db_session.flush()

        # Create overdue circulation
        circulation = CirculationTransaction(
            borrower_id=borrower.id,
            item_id=item.id,
            bibliographic_record_id=biblio.id,
            checkout_date=datetime.utcnow() - timedelta(days=20),
            due_date=date.today() - timedelta(days=5),
            checked_out_by="test",
        )
        db_session.add(circulation)
        db_session.commit()

        # Test
        overdue, total = report_service.get_overdue_items(db_session)

        assert len(overdue) == 1
        assert total == 1
        assert overdue[0]["item_id"] == "785"
        assert overdue[0]["shelf_location"] == "Romans"
        assert overdue[0]["call_number"] == "800.000"
        assert overdue[0]["subtitle"] == "Test Subtitle"
        assert overdue[0]["collection"] == "Test Collection"
        assert overdue[0]["series_number"] == "4"
        assert overdue[0]["days_overdue"] == 5

    def test_get_overdue_items_no_overdue(self, db_session):
        """Test when there are no overdue items."""
        overdue, total = report_service.get_overdue_items(db_session)
        assert len(overdue) == 0
        assert total == 0

    def test_get_overdue_items_filter_by_class(self, db_session):
        """Test filtering overdue items by class."""
        # Create two classes
        class_a = Class(name="CP-A")
        class_b = Class(name="CP-B")
        db_session.add_all([class_a, class_b])
        db_session.flush()

        # Create borrowers in different classes
        borrower_a = Borrower(
            borrower_id="101",
            first_name="Student",
            last_name="A",
            full_name="Student A",
            role="student",
            class_id=class_a.id,
            active=True,
        )
        borrower_b = Borrower(
            borrower_id="102",
            first_name="Student",
            last_name="B",
            full_name="Student B",
            role="student",
            class_id=class_b.id,
            active=True,
        )
        db_session.add_all([borrower_a, borrower_b])
        db_session.flush()

        # Create overdue items for each borrower
        for idx, borrower in enumerate([borrower_a, borrower_b]):
            biblio = BibliographicRecord(title=f"Book {idx}", medium_type="Livre")
            db_session.add(biblio)
            db_session.flush()

            item = Item(
                item_id=f"78{idx}",
                bibliographic_record_id=biblio.id,
                status="on_loan",
                loanable=True,
            )
            db_session.add(item)
            db_session.flush()

            circulation = CirculationTransaction(
                borrower_id=borrower.id,
                item_id=item.id,
                bibliographic_record_id=biblio.id,
                checkout_date=datetime.utcnow() - timedelta(days=20),
                due_date=date.today() - timedelta(days=5),
                checked_out_by="test",
            )
            db_session.add(circulation)

        db_session.commit()

        # Test filtering by class
        overdue_class_a, total_a = report_service.get_overdue_items(db_session, class_name="CP-A")
        assert len(overdue_class_a) == 1
        assert total_a == 1
        assert overdue_class_a[0]["class_name"] == "CP-A"

        overdue_class_b, total_b = report_service.get_overdue_items(db_session, class_name="CP-B")
        assert len(overdue_class_b) == 1
        assert total_b == 1
        assert overdue_class_b[0]["class_name"] == "CP-B"

    def test_get_overdue_summary_by_class(self, db_session):
        """Test getting overdue summary grouped by class."""
        # Create classes
        class_a = Class(name="CP-A")
        class_b = Class(name="CP-B")
        db_session.add_all([class_a, class_b])
        db_session.flush()

        # Create borrowers
        borrower_a = Borrower(
            borrower_id="101",
            first_name="Student",
            last_name="A",
            full_name="Student A",
            role="student",
            class_id=class_a.id,
            active=True,
        )
        borrower_b = Borrower(
            borrower_id="102",
            first_name="Student",
            last_name="B",
            full_name="Student B",
            role="student",
            class_id=class_b.id,
            active=True,
        )
        db_session.add_all([borrower_a, borrower_b])
        db_session.flush()

        # Create 2 overdue items for class A, 1 for class B
        for idx in range(3):
            borrower = borrower_a if idx < 2 else borrower_b
            biblio = BibliographicRecord(title=f"Book {idx}", medium_type="Livre")
            db_session.add(biblio)
            db_session.flush()

            item = Item(
                item_id=f"78{idx}",
                bibliographic_record_id=biblio.id,
                status="on_loan",
                loanable=True,
            )
            db_session.add(item)
            db_session.flush()

            circulation = CirculationTransaction(
                borrower_id=borrower.id,
                item_id=item.id,
                bibliographic_record_id=biblio.id,
                checkout_date=datetime.utcnow() - timedelta(days=20),
                due_date=date.today() - timedelta(days=5),
                checked_out_by="test",
            )
            db_session.add(circulation)

        db_session.commit()

        # Test summary
        summary = report_service.get_overdue_summary_by_class(db_session)
        assert len(summary) == 2
        assert summary[0]["class_name"] == "CP-A"
        assert summary[0]["overdue_count"] == 2
        assert summary[1]["class_name"] == "CP-B"
        assert summary[1]["overdue_count"] == 1






class TestCirculationStatistics:
    """Test circulation statistics reporting."""

    def test_get_circulation_statistics(self, db_session):
        """Test getting overall circulation statistics."""
        borrower = Borrower(
            borrower_id="101",
            first_name="Test",
            last_name="User",
            full_name="Test User",
            role="student",
            active=True,
        )
        db_session.add(borrower)
        db_session.flush()

        # Create items and circulations
        for i in range(3):
            biblio = BibliographicRecord(title=f"Book {i}", medium_type="Livre")
            db_session.add(biblio)
            db_session.flush()

            item = Item(
                item_id=f"78{i}",
                bibliographic_record_id=biblio.id,
                status="available",
                loanable=True,
            )
            db_session.add(item)
            db_session.flush()

            if i == 0:
                # Active loan
                circ = CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=biblio.id,
                    checkout_date=datetime.utcnow() - timedelta(days=5),
                    due_date=date.today() + timedelta(days=9),
                    checked_out_by="test",
                )
            elif i == 1:
                # Overdue loan
                circ = CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=biblio.id,
                    checkout_date=datetime.utcnow() - timedelta(days=20),
                    due_date=date.today() - timedelta(days=6),
                    checked_out_by="test",
                )
            else:
                # Returned on time
                circ = CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=biblio.id,
                    checkout_date=datetime.utcnow() - timedelta(days=30),
                    due_date=date.today() - timedelta(days=16),
                    return_date=datetime.utcnow() - timedelta(days=17),
                    checked_out_by="test",
                )
            db_session.add(circ)

        db_session.commit()

        # Test
        stats = report_service.get_circulation_statistics(db_session, period="year")

        assert stats["total_checkouts"] == 3
        assert stats["items_on_loan"] == 2
        assert stats["overdue_items"] == 1


class TestBorrowerStatistics:
    """Test borrower-specific statistics."""

    def test_get_borrower_statistics(self, db_session):
        """Test getting statistics for a borrower."""
        borrower = Borrower(
            borrower_id="101",
            first_name="Test",
            last_name="User",
            full_name="Test User",
            role="student",
            active=True,
        )
        db_session.add(borrower)
        db_session.flush()

        # Create items
        for i in range(2):
            biblio = BibliographicRecord(title=f"Book {i}", medium_type="Livre")
            db_session.add(biblio)
            db_session.flush()

            item = Item(
                item_id=f"78{i}",
                bibliographic_record_id=biblio.id,
                status="available",
                loanable=True,
            )
            db_session.add(item)
            db_session.flush()

            if i == 0:
                # Current loan
                circ = CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=biblio.id,
                    checkout_date=datetime.utcnow() - timedelta(days=5),
                    due_date=date.today() + timedelta(days=9),
                    checked_out_by="test",
                )
            else:
                # Returned
                circ = CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=biblio.id,
                    checkout_date=datetime.utcnow() - timedelta(days=30),
                    due_date=date.today() - timedelta(days=16),
                    return_date=datetime.utcnow() - timedelta(days=17),
                    checked_out_by="test",
                )
            db_session.add(circ)

        db_session.commit()

        # Test
        stats = report_service.get_borrower_statistics(db_session, borrower.id)

        assert stats["total_checkouts"] == 2
        assert stats["current_loans"] == 1


class TestHoldsReport:
    """Test holds/reservations reporting."""





class TestActiveLoansReport:
    """Test active loans reporting."""




    def test_active_loans_page_paginates_over_more_than_1000_rows(self, db_session):
        record = BibliographicRecord(title="Bulk active loans", medium_type="Livre", authors="[]")
        borrower = Borrower(
            borrower_id="bulk-active-reader",
            first_name="Test",
            last_name="Reader",
            full_name="Test Reader",
            role="student",
            active=True,
        )
        db_session.add_all([record, borrower])
        db_session.flush()

        items = [
            Item(
                item_id=f"bulk-active-{index:04d}",
                bibliographic_record_id=record.id,
                status="on_loan",
                loanable=True,
            )
            for index in range(1001)
        ]
        db_session.add_all(items)
        db_session.flush()
        db_session.add_all(
            [
                CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=record.id,
                    checkout_date=datetime(2026, 1, 1),
                    due_date=date(2026, 1, 15),
                    checked_out_by="test",
                )
                for item in items
            ]
        )
        db_session.commit()

        page, total = report_service.get_active_loans_page(db_session, limit=25, offset=1000)

        assert total == 1001
        assert len(page) == 1
        assert page[0]["item_id"] == "bulk-active-1000"


class TestCirculationStatisticsPeriods:
    def test_get_circulation_statistics_periods(self, db_session):
        """Test get_circulation_statistics with monthly and all-time periods."""
        # Just run queries to cover period blocks
        stats_month = report_service.get_circulation_statistics(db_session, period="month")
        assert stats_month["period"] == "Last 30 days"

        stats_all = report_service.get_circulation_statistics(db_session, period="all-time")
        assert stats_all["period"] == "All time"
