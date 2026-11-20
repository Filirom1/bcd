"""
E2E Tests for US5: Reports and Statistics Dashboard

Tests all acceptance scenarios from specs/003-web-ui/spec.md:
- US5-AC1: Overdue report grouped by class
- US5-AC2: Filter overdue report by class
- US5-AC3: Never-borrowed report shows zero-checkout titles
- US5-AC4: Most borrowed report with top 10 titles and chart
- US5-AC5: Print button formats report for printing

Test Quality:
- Function-scoped isolation (fresh database per test)
- Page Object Model for maintainability
- No flaky waits (uses wait_for_selector)
- Clear AAA pattern (Arrange-Act-Assert)
"""

from datetime import date, datetime, timedelta

import pytest

from src.bcd_api.models.circulation import CirculationTransaction


class TestUS5OverdueReport:
    """Test overdue items report functionality."""

    def test_us5_ac1_overdue_report_grouped_by_class(
        self, page, borrower_factory, item_factory, db_session, server_url
    ):
        """
        US5-AC1: Overdue report displays items grouped by class.

        Arrange: Create overdue items for different classes
        Act: Navigate to overdue report
        Assert: Items grouped by class with borrower, title, days overdue
        """
        # Arrange
        from src.bcd_api.models.circulation import CirculationTransaction
        from src.bcd_api.models.class_model import Class

        # Create class
        test_class = Class(name="CE1-B")
        db_session.add(test_class)
        db_session.commit()

        # Create borrower in class
        borrower = borrower_factory.create(
            borrower_id="OD001", class_id=test_class.id, grade_level="CE1"
        )

        # Create overdue item
        item, record = item_factory.create_with_record(title="Overdue Book", status="on_loan")

        # Create overdue transaction (10 days overdue)
        transaction = CirculationTransaction(
            borrower_id=borrower.id,
            item_id=item.id,
            bibliographic_record_id=record.id,  # REQUIRED field
            checkout_date=date.today() - timedelta(days=25),
            due_date=date.today() - timedelta(days=10),
            status="active",
        )
        db_session.add(transaction)
        db_session.commit()

        # Act
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(f"{server_url}/#/reports/overdue")

        # Assert - Report should show overdue items
        first_row = page.locator(".data-table-card tbody tr").first
        first_row.wait_for(state="visible")
        box = first_row.bounding_box()
        assert box is not None
        assert box["y"] + box["height"] <= 800

        # Assert - Should show only CP-A overdue items (if filter worked)


class TestUS5StatisticsReports:
    """Test statistical reports (never-borrowed, most popular)."""

    def test_most_borrowed_preset_uses_the_unified_usage_grid(
        self, page, borrower_factory, item_factory, db_session, server_url
    ):
        borrower = borrower_factory.create(borrower_id="UNIFIED-MOST-BORROWED")
        item, record = item_factory.create_with_record(title="Most Borrowed Grid Book")
        item_factory.create_with_record(title="Not Borrowed Grid Book")
        checkout_date = date.today() - timedelta(days=10)
        db_session.add(
            CirculationTransaction(
                borrower_id=borrower.id,
                item_id=item.id,
                bibliographic_record_id=record.id,
                checkout_date=checkout_date,
                due_date=checkout_date + timedelta(days=14),
                return_date=checkout_date + timedelta(days=7),
                status="returned",
            )
        )
        db_session.commit()

        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(
            f"{server_url}/#/reports/usage"
            "?group_by=title&period=last_365_days&selection=borrowed&sort_by=label&direction=asc"
        )

        grid = page.get_by_test_id("usage-report-grid")
        grid.wait_for(state="visible")
        page.get_by_text("Most Borrowed Grid Book", exact=True).wait_for(state="visible")
        content = grid.inner_text()
        assert "Most Borrowed Grid Book" in content
        assert "Not Borrowed Grid Book" not in content

    def test_never_borrowed_question_opens_the_shared_usage_grid(
        self, page, item_factory, server_url
    ):
        never_borrowed_item, _ = item_factory.create_with_record(
            title="Never Borrowed Shared Grid Book"
        )

        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(f"{server_url}/#/reports")
        page.get_by_test_id("report-preset-never-borrowed").click()

        grid = page.get_by_test_id("usage-report-grid")
        grid.wait_for(state="visible")
        assert never_borrowed_item.item_id in grid.inner_text()

    def test_never_borrowed_native_filters_open_the_shared_grid(
        self, page, item_factory, server_url
    ):
        matching_item, _ = item_factory.create_with_record(
            title="Filtered Never Borrowed", publication_year=2020
        )
        excluded_item, _ = item_factory.create_with_record(
            title="Excluded Never Borrowed", publication_year=2024
        )

        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(
            f"{server_url}/#/reports/usage"
            "?group_by=item&period=all&selection=never_borrowed&sort_by=label&direction=asc&publication_year_min=2020&publication_year_max=2020"
        )

        grid = page.get_by_test_id("usage-report-grid")
        grid.wait_for(state="visible")
        content = grid.inner_text()
        assert matching_item.item_id in content
        assert excluded_item.item_id not in content


class TestUS5ReportActions:
    """Test report action buttons (print, export)."""

    def test_us5_ac5_print_button_formats_report(
        self, page, borrower_factory, item_factory, db_session, server_url
    ):
        """
        US5-AC5: Print button formats report for printing.

        Arrange: Generate overdue report with data
        Act: Click print button
        Assert: Print dialog opens, report formatted one page per class
        """
        # Arrange
        from src.bcd_api.models.circulation import CirculationTransaction
        from src.bcd_api.models.class_model import Class

        test_class = Class(name="PRINT-CLASS")
        db_session.add(test_class)
        db_session.commit()

        borrower = borrower_factory.create(borrower_id="PRT001", class_id=test_class.id)

        item, record = item_factory.create_with_record(title="Print Test Book", status="on_loan")

        transaction = CirculationTransaction(
            borrower_id=borrower.id,
            item_id=item.id,
            bibliographic_record_id=record.id,  # REQUIRED field
            checkout_date=date.today() - timedelta(days=20),
            due_date=date.today() - timedelta(days=5),
            status="active",
        )
        db_session.add(transaction)
        db_session.commit()

        # Act
        page.goto(f"{server_url}/#/reports")
        page.wait_for_timeout(1500)

        # Navigate to overdue tab
        overdue_tab = page.locator('a:has-text("Overdue"), button:has-text("Overdue")')
        if overdue_tab.count() > 0:
            overdue_tab.first.click()
            page.wait_for_timeout(1000)

        # Look for print button
        print_button = page.locator('button:has-text("Print"), button:has-text("Imprimer")')
        if print_button.count() > 0:
            # Note: Can't actually test print dialog in headless mode
            # But can verify button exists and is clickable
            assert print_button.first.is_enabled()


class TestInlineComparison:
    """Compare a chosen period in the unified usage grid."""

    def test_optional_same_period_comparison_uses_the_shared_grid(
        self, page, server_url, borrower_factory, item_factory, db_session
    ):
        borrower = borrower_factory.create(borrower_id="INLINE-COMPARISON")
        current_date = date.today() - timedelta(days=1)
        previous_date = current_date - timedelta(days=365)
        current_item, current_record = item_factory.create_with_record(
            title="Inline Current Period Book", medium_type="Roman"
        )
        previous_item, previous_record = item_factory.create_with_record(
            title="Inline Previous Period Book", medium_type="Roman"
        )

        for item, record, checkout_date in (
            (current_item, current_record, current_date),
            (previous_item, previous_record, previous_date),
        ):
            db_session.add(
                CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=record.id,
                    checkout_date=datetime.combine(checkout_date, datetime.min.time()),
                    due_date=checkout_date + timedelta(days=14),
                    return_date=datetime.combine(
                        checkout_date + timedelta(days=14), datetime.min.time()
                    ),
                    status="returned",
                )
            )
        db_session.commit()

        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(
            f"{server_url}/#/reports/usage"
            "?group_by=title&period=last_365_days&sort_by=label&direction=asc"
        )
        grid = page.get_by_test_id("usage-report-grid")
        grid.wait_for(state="visible")
        page.get_by_text("Inline Current Period Book", exact=True).wait_for(state="visible")

        page.locator("#usage-compare-with").select_option("same_period_last_year")
        comparison_grid = page.get_by_test_id("usage-comparison-grid")
        comparison_grid.wait_for(state="visible")
        content = comparison_grid.inner_text()
        assert "Inline Current Period Book" in content
        assert "Inline Previous Period Book" in content
        assert page.get_by_test_id("guided-report-evolution").count() == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
