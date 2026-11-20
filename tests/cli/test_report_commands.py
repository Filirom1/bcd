from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from src.bcd_cli.commands.report import report


def resp(data, status=200):
    r = MagicMock(status_code=status)
    r.json.return_value = data
    r.text = "error"
    return r


def test_overdue_report_empty():
    client = MagicMock()
    client.get.return_value = resp({"total_overdue": 0, "items": []})
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["overdue", "--class", "CP"])
    assert result.exit_code == 0
    assert "No overdue items" in result.output
    client.get.assert_called_once()


def test_overdue_report_shows_summary_and_details():
    client = MagicMock()
    client.get.side_effect = [
        resp(
            {
                "total_overdue": 1,
                "items": [
                    {
                        "borrower_name": "Alice",
                        "class_name": "CP",
                        "item_id": "I1",
                        "title": "Book",
                        "due_date": "2025-01-01",
                        "days_overdue": 3,
                    }
                ],
            }
        ),
        resp({"classes": [{"class_name": "CP", "overdue_count": 1}]}),
    ]
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["overdue", "--academic-year", "2025-2026"])
    assert result.exit_code == 0
    assert "Alice" in result.output
    assert "CP" in result.output
    assert "+3j" in result.output


def test_most_borrowed_uses_unified_usage_report():
    client = MagicMock()
    client.get.return_value = resp(
        {
            "groups": [
                {
                    "rank": 1,
                    "label": "Book",
                    "copy_count": 2,
                    "loan_count": 8,
                    "rotation": 4,
                }
            ]
        }
    )
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["most-borrowed", "--period", "month", "--limit", "5"])
    assert result.exit_code == 0
    assert "Book" in result.output
    assert client.get.call_args.args[0] == "/api/v1/reports/usage"
    assert client.get.call_args.kwargs["params"] == {
        "group_by": "title",
        "loan_count_min": 1,
        "sort_by": "loans",
        "direction": "desc",
        "limit": 5,
        "report_period": "last_30_days",
    }


def test_most_borrowed_maps_week_to_last_seven_days():
    client = MagicMock()
    client.get.return_value = resp({"groups": []})
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["most-borrowed", "--period", "week"])
    assert result.exit_code == 0
    params = client.get.call_args.kwargs["params"]
    assert params["report_period"] == "last_7_days"
    assert params["loan_count_min"] == 1


def test_statistics_displays_counts():
    client = MagicMock()
    client.get.return_value = resp(
        {
            "period": "year",
            "total_checkouts": 10,
            "items_on_loan": 2,
            "overdue_items": 1,
            "active_borrowers": 5,
            "average_loans_per_day": 0.5,
        }
    )
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["statistics"])
    assert result.exit_code == 0
    assert "10" in result.output
    assert "0.5" in result.output


@pytest.mark.parametrize(
    ("start_month", "expected_start", "expected_end"),
    [(9, "2025-09-01", "2026-08-31"), (8, "2025-08-01", "2026-07-31")],
)
def test_never_borrowed_uses_configured_school_year_filter(
    start_month, expected_start, expected_end
):
    client = MagicMock()
    client.get.side_effect = [
        resp({"academic_year_start_month": start_month}),
        resp({"pagination": {"total": 0}, "groups": []}),
    ]
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(
            report, ["never-borrowed", "--academic-year", "2025-2026", "--limit", "10"]
        )
    assert result.exit_code == 0
    assert "No titles without recorded loans" in result.output
    assert [call.args[0] for call in client.get.call_args_list] == [
        "/api/v1/admin/settings",
        "/api/v1/reports/usage",
    ]
    assert client.get.call_args.kwargs["params"] == {
        "group_by": "title",
        "report_period": "all",
        "loan_count_all_max": 0,
        "sort_by": "label",
        "direction": "asc",
        "limit": 10,
        "acquired_from": expected_start,
        "acquired_to": expected_end,
    }


def test_usage_report_explains_how_to_refresh_missing_snapshot():
    client = MagicMock()
    client.get.return_value = resp({}, status=409)
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["never-borrowed"])
    assert result.exit_code == 0
    assert "POST /api/v1/reports/usage/refresh" in " ".join(result.output.split())


def test_never_borrowed_rejects_malformed_school_year():
    client = MagicMock()
    with patch("src.bcd_cli.commands.report.get_client", return_value=client):
        result = CliRunner().invoke(report, ["never-borrowed", "--academic-year", "2025-2027"])
    assert result.exit_code != 0
    assert "Use a consecutive school year" in result.output
    client.get.assert_not_called()
