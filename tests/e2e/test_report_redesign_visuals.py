"""Opt-in visual captures for the unified reports redesign.

These captures use the isolated E2E database and never touch a configured BCD
catalog. Run with BCD_CAPTURE_REPORT_VISUALS=1 and pytest -o addopts=''.
"""

import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from src.bcd_api.models.circulation import CirculationTransaction

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.environ.get("BCD_CAPTURE_REPORT_VISUALS") != "1",
        reason="Set BCD_CAPTURE_REPORT_VISUALS=1 to write review screenshots",
    ),
]


def test_capture_unified_report_review_screenshots(
    page, server_url, borrower_factory, item_factory, db_session
):
    """Capture usage, inline comparison and CREW views."""
    today = date.today()
    borrower = borrower_factory.create(borrower_id="VISUAL-REPORTS")

    current_item, current_record = item_factory.create_with_record(
        title="Le Petit Prince — usage actuel", medium_type="Roman"
    )
    previous_item, previous_record = item_factory.create_with_record(
        title="Contes du monde — période précédente", medium_type="Livre"
    )
    crew_item, crew_record = item_factory.create_with_record(
        title="Documentaire à examiner",
        medium_type="Documentaire",
        publication_year=today.year - 15,
        acquisition_date=today - timedelta(days=1500),
    )
    crew_item.condition = "damaged"
    db_session.add(crew_item)

    current_checkout = today - timedelta(days=3)
    previous_checkout = current_checkout - timedelta(days=365)
    for item, record, checkout_day in (
        (current_item, current_record, current_checkout),
        (previous_item, previous_record, previous_checkout),
    ):
        db_session.add(
            CirculationTransaction(
                borrower_id=borrower.id,
                item_id=item.id,
                bibliographic_record_id=record.id,
                checkout_date=datetime.combine(checkout_day, time.min),
                due_date=checkout_day + timedelta(days=14),
                return_date=datetime.combine(checkout_day + timedelta(days=7), time.min),
                status="returned",
            )
        )
    db_session.commit()

    output_dir = (
        Path(__file__).resolve().parents[2] / "test-results/screenshots/report-redesign-after"
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size({"width": 1280, "height": 800})

    page.goto(f"{server_url}/#/reports/usage?preset=usage")
    page.get_by_test_id("usage-report-grid").wait_for(state="visible")
    page.get_by_text("Le Petit Prince — usage actuel", exact=True).wait_for(state="visible")
    page.get_by_test_id("usage-focus-collection").locator("summary").click()
    page.get_by_test_id("usage-graphical-facets").wait_for(state="visible")
    page.screenshot(path=str(output_dir / "fr-usage-unifie.png"), full_page=True)

    page.get_by_role("button", name="EN", exact=True).click()
    page.locator("#usage-compare-with").select_option("same_period_last_year")
    comparison_grid = page.get_by_test_id("usage-comparison-grid")
    comparison_grid.wait_for(state="visible")
    page.get_by_text("Le Petit Prince — usage actuel", exact=True).wait_for(state="visible")
    page.get_by_text("Contes du monde — période précédente", exact=True).wait_for(state="visible")
    page.screenshot(path=str(output_dir / "en-comparaison-a-b.png"), full_page=True)

    page.get_by_role("button", name="FR", exact=True).click()

    page.evaluate("window.localStorage.removeItem('bcd_usage_columns_v1')")
    page.goto(
        f"{server_url}/#/reports/usage"
        "?group_by=item&period=last_730_days&selection=low_circulation&sort_by=label&direction=asc"
    )
    crew_grid = page.get_by_test_id("usage-report-grid")
    crew_grid.wait_for(state="visible")
    crew_grid.locator("tbody tr").first.wait_for(state="visible")
    crew_grid.get_by_text("Le Petit Prince — usage actuel", exact=True).wait_for(state="visible")
    page.screenshot(path=str(output_dir / "fr-crew-faible-circulation.png"), full_page=True)

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{server_url}/#/reports/usage?preset=usage")
    mobile_grid = page.get_by_test_id("usage-report-grid")
    mobile_grid.wait_for(state="visible")
    mobile_grid.scroll_into_view_if_needed()
    overflow = page.evaluate(
        """() => {
        const tableViewport = document.querySelector('[data-testid="usage-report-grid"] .table-responsive');
        window.scrollTo(innerWidth, 0);
        return {
            horizontalPageOffset: window.scrollX,
            tableOverflow: tableViewport ? getComputedStyle(tableViewport).overflowX : null,
        };
    }"""
    )
    assert overflow["horizontalPageOffset"] == 0, overflow
    assert overflow["tableOverflow"] in {"auto", "scroll"}, overflow
    page.screenshot(path=str(output_dir / "fr-usage-mobile.png"), full_page=True)
