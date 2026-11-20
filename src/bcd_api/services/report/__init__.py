"""Report Service Package Façade

Main entry point for generating library reports and statistics.
Re-exports implementations from internal report submodules.
"""

from .loans import (
    _deserialize_authors,
    get_active_loans_page,
    get_holds_report_page,
    get_overdue_items,
    get_overdue_summary_by_class,
)
from .stats import (
    get_borrower_statistics,
    get_circulation_statistics,
)
from .usage.comparison import get_usage_comparison
from .usage.facets import get_usage_facet_options
from .usage.report import get_usage_report
from .usage_snapshot import get_usage_snapshot_status, refresh_usage_snapshot

__all__ = [
    "_deserialize_authors",
    "get_overdue_items",
    "get_overdue_summary_by_class",
    "get_holds_report_page",
    "get_active_loans_page",
    "get_circulation_statistics",
    "get_borrower_statistics",
    "get_usage_report",
    "get_usage_comparison",
    "refresh_usage_snapshot",
    "get_usage_snapshot_status",
    "get_usage_facet_options",
]
