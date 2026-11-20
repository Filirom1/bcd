from src.bcd_api.api.v1.reports import operational
from src.bcd_api.services import report as report_service


def test_overdue_report_paginates_results(monkeypatch):
    items = [{"id": i} for i in range(5)]

    def mock_get_overdue_items(db, class_name=None, academic_year=None, limit=None, offset=None):
        off = offset or 0
        lim = limit or 5
        return items[off : off + lim], len(items)

    monkeypatch.setattr(report_service, "get_overdue_items", mock_get_overdue_items)
    result = operational.get_overdue_report(limit=2, offset=1, db="db")
    assert result == {"total_overdue": 5, "items": [{"id": 1}, {"id": 2}], "limit": 2, "offset": 1}


def test_overdue_summary_counts_classes(monkeypatch):
    summary = [{"class_name": "CP", "overdue_count": 2}, {"class_name": "CE1", "overdue_count": 3}]
    monkeypatch.setattr(
        report_service,
        "get_overdue_summary_by_class",
        lambda db, academic_year=None: summary,
    )
    result = operational.get_overdue_summary_by_class(academic_year="2025", db="db")
    assert result == {"classes": summary, "total_overdue": 5}
