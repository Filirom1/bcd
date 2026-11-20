from src.bcd_api.api.v1.reports import operational
from src.bcd_api.services import report as report_service


def test_circulation_statistics_delegates(monkeypatch):
    monkeypatch.setattr(
        report_service, "get_circulation_statistics", lambda db, period: {"period": period}
    )
    assert operational.get_circulation_statistics(period="month", db="db") == {"period": "month"}


def test_borrower_statistics_delegates(monkeypatch):
    monkeypatch.setattr(
        report_service,
        "get_borrower_statistics",
        lambda db, borrower_id: {"borrower_id": borrower_id},
    )
    assert operational.get_borrower_statistics(7, db="db") == {"borrower_id": 7}


def test_holds_report_paginates(monkeypatch):
    holds = [{"id": i} for i in range(3)]
    calls = []

    def page(*args, **kwargs):
        calls.append(kwargs)
        return holds[1:2], len(holds)

    monkeypatch.setattr(report_service, "get_holds_report_page", page)
    result = operational.get_holds_report(status="ready", limit=1, offset=1, db="db")
    assert result["total_holds"] == 3
    assert result["items"] == [{"id": 1}]
    assert calls[0]["limit"] == 1
    assert calls[0]["offset"] == 1


def test_active_loans_report_paginates(monkeypatch):
    loans = [{"id": i} for i in range(3)]
    calls = []

    def page(*args, **kwargs):
        calls.append(kwargs)
        return loans[1:3], len(loans)

    monkeypatch.setattr(report_service, "get_active_loans_page", page)
    result = operational.get_active_loans_report(class_name="CP", limit=2, offset=1, db="db")
    assert result["total_active_loans"] == 3
    assert result["items"] == [{"id": 1}, {"id": 2}]
    assert calls[0]["limit"] == 2
    assert calls[0]["offset"] == 1
    assert calls[0]["class_name"] == "CP"
