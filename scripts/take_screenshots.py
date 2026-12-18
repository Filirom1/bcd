#!/usr/bin/env python3
"""Take screenshots of the current BCD Vue application pages for documentation.

Run this periodically to keep documentation screenshots up to date.

Usage:
    python scripts/take_screenshots.py

Requirements:
    - BCD server must be running on http://127.0.0.1:8888
    - Playwright must be installed: pip install playwright
    - Playwright browsers: playwright install chromium

Output:
    Screenshots saved to docs/screenshots/
"""

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SCREENSHOT_DIR = REPOSITORY_ROOT / "docs" / "screenshots"

# Keep this list aligned with the current routes in src/bcd_web_vue/js/router.js.
# Report presets are rendered by /reports/usage; the old standalone
# /reports/most-borrowed and /reports/never-borrowed routes no longer exist.
PAGES_TO_CAPTURE = [
    {
        "name": "Checkout",
        "path": "/#/checkout",
        "filename": "01-checkout.png",
        "wait_selector": ".checkout-page",
    },
    {
        "name": "Return",
        "path": "/#/return",
        "filename": "02-return.png",
        "wait_selector": ".return-page",
    },
    {
        "name": "Catalog",
        "path": "/#/catalog",
        "filename": "03-catalog.png",
        "wait_selector": ".page-title",
    },
    {
        "name": "Cataloging",
        "path": "/#/cataloging",
        "filename": "04-cataloging.png",
        "wait_selector": ".cataloging-page",
    },
    {
        "name": "Borrowers",
        "path": "/#/borrowers",
        "filename": "05-borrowers.png",
        "wait_selector": ".borrowers-page",
    },
    {
        "name": "Classes",
        "path": "/#/classes",
        "filename": "06-classes.png",
        "wait_selector": ".classes-page",
    },
    {
        "name": "Reports — Overdue",
        "path": "/#/reports/overdue",
        "filename": "07-reports-overdue.png",
        "wait_selector": ".page-title",
    },
    {
        "name": "Reports — Most Borrowed",
        "path": "/#/reports/usage?group_by=title&report_period=last_365_days&cql=stats.loanCount%20%3E%3D%201&sort_by=loans&direction=desc",
        "filename": "08-reports-most-borrowed.png",
        "wait_selector": ".usage-report",
    },
    {
        "name": "Reports — Never Borrowed",
        "path": "/#/reports/usage?group_by=item&report_period=all&cql=stats.loanCountAll%20%3C%3D%200&sort_by=label&direction=asc",
        "filename": "09-reports-never-borrowed.png",
        "wait_selector": ".usage-report",
    },
    {
        "name": "Settings",
        "path": "/#/settings",
        "filename": "10-settings.png",
        "wait_selector": ".page-container .page-title",
    },
    {
        "name": "Print — Student Cards",
        "path": "/#/print/borrowers/cards",
        "filename": "11-print-cards.png",
        "wait_selector": ".print-page .print-toolbar",
    },
    {
        "name": "Print — Item Labels",
        "path": "/#/print/catalog/labels",
        "filename": "12-print-labels.png",
        "wait_selector": ".card-header h5",
    },
    {
        "name": "Activity Timeline",
        "path": "/#/activity",
        "filename": "13-activity.png",
        "wait_selector": ".activity-timeline-page",
    },
    {
        "name": "Inventory",
        "path": "/#/inventory",
        "filename": "14-inventory.png",
        "wait_selector": ".inventory-page",
    },
    {
        "name": "Collections",
        "path": "/#/collections",
        "filename": "15-collections.png",
        "wait_selector": ".collections-local-card",
    },
    {
        "name": "Reports — Overview",
        "path": "/#/reports",
        "filename": "16-reports-overview.png",
        "wait_selector": ".report-entry",
    },
    {
        "name": "Reports — Active Loans",
        "path": "/#/reports/active-loans",
        "filename": "17-reports-active-loans.png",
        "wait_selector": ".page-title",
    },
    {
        "name": "Reports — Holds",
        "path": "/#/reports/holds",
        "filename": "18-reports-holds.png",
        "wait_selector": ".page-title",
    },
    {
        "name": "Reports — Usage",
        "path": "/#/reports/usage",
        "filename": "19-reports-usage.png",
        "wait_selector": ".usage-report",
    },
    {
        "name": "Print — Borrower Reference",
        "path": "/#/print/borrowers/reference",
        "filename": "20-print-reference.png",
        "wait_selector": ".print-page .print-toolbar",
    },
    {
        "name": "Settings — External Catalog Sources",
        "path": "/#/settings/external-sources",
        "filename": "21-settings-external-sources.png",
        "wait_selector": ".page-title",
    },
]


async def take_screenshots(base_url="http://127.0.0.1:8888"):
    """Take screenshots of all configured BCD pages."""
    print(f"Taking screenshots from {base_url}")
    print("=" * 60)
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            locale="fr-FR",
        )
        page = await context.new_page()

        try:
            print(f"\nChecking if server is running at {base_url}...")
            response = await page.goto(
                base_url, wait_until="networkidle", timeout=5000
            )
            if response is None or response.status != 200:
                status = response.status if response else "no response"
                print(f"ERROR: Server returned {status}")
                print("\nPlease start the BCD server first:")
                print(
                    "  python -m uvicorn src.bcd_api.main:app "
                    "--host 127.0.0.1 --port 8000"
                )
                return False

            print("Server is running\n")

            for page_info in PAGES_TO_CAPTURE:
                print(f"Capturing: {page_info['name']}...", end=" ", flush=True)
                url = f"{base_url}{page_info['path']}"
                await page.goto(url, wait_until="networkidle")

                # Fail instead of saving a screenshot of an unknown route or a
                # loading shell if a route/component has changed unexpectedly.
                await page.wait_for_selector(page_info["wait_selector"], timeout=10_000)
                await page.wait_for_timeout(800)

                screenshot_path = SCREENSHOT_DIR / page_info["filename"]
                await page.screenshot(path=str(screenshot_path), full_page=False)
                size_kb = screenshot_path.stat().st_size / 1024
                print(f"Saved ({size_kb:.1f} KB)")

            print("\n" + "=" * 60)
            print(f"All screenshots saved to {SCREENSHOT_DIR}/")
            return True

        except Exception as error:
            print(f"\n\nERROR: {error}")
            print("\nTroubleshooting:")
            print("1. Make sure the BCD server is running:")
            print(
                "   python -m uvicorn src.bcd_api.main:app "
                "--host 127.0.0.1 --port 8000"
            )
            print("\n2. Make sure Playwright is installed:")
            print("   pip install playwright")
            print("   playwright install chromium")
            return False

        finally:
            await browser.close()


async def main():
    """Main entry point."""
    success = await take_screenshots()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    asyncio.run(main())
