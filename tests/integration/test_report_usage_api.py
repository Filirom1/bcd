"""Contract tests for the grouped-usage API routes and response schemas."""

import csv
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Lock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from src.bcd_api.api.v1.reports import router
from src.bcd_api.api.v1.reports.usage import _safe_csv_cell
from src.bcd_api.core.config import settings
from src.bcd_api.core.database import Base
from src.bcd_api.core.deps import get_db
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item


def test_safe_csv_cell_preserves_negative_numbers_and_neutralizes_controls():
    assert _safe_csv_cell(-2) == -2
    assert _safe_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert _safe_csv_cell("\t=1\r\n+2") == "' =1  +2"


def test_usage_period_api_contract_exposes_only_report_period(usage_api_client):
    client, _ = usage_api_client
    schema = client.get("/openapi.json").json()

    for path in (
        "/reports/usage",
        "/reports/usage/comparison",
        "/reports/usage-facets/{field}",
    ):
        parameters = schema["paths"][path]["get"]["parameters"]
        parameter_names = {parameter["name"] for parameter in parameters}
        assert "report_period" in parameter_names
        assert "period" not in parameter_names
        assert "cql" in parameter_names
        assert "only_missing_last_inventoried_at" not in parameter_names
        assert "include_missing_last_inventoried_at" not in parameter_names

    export_properties = schema["components"]["schemas"]["UsageExportRequest"]["properties"]
    assert "report_period" in export_properties
    assert "period" not in export_properties


@pytest.fixture
def usage_api_client(tmp_path, monkeypatch):
    database_path = tmp_path / "usage-api.sqlite"
    analytics_path = tmp_path / "usage-api-analytics.sqlite"
    monkeypatch.setattr(settings, "analytics_database_url", f"sqlite:///{analytics_path}")
    engine = create_engine(
        f"sqlite:///{database_path}",
        connect_args={"check_same_thread": False},
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()
    bd = BibliographicRecord(
        title="Comics volume",
        subtitle="A magical classroom",
        authors=json.dumps(["A. Author"]),
        collection="Saga",
        series_number="1",
        description="Une école magique",
        medium_type="Bande dessinée",
        level="CP",
        language="fr",
        target_audience="child",
    )
    novel = BibliographicRecord(
        title="Novel",
        authors=json.dumps(["B, Writer"]),
        collection="Romans",
        medium_type="Livre",
        target_audience="child",
    )
    db.add_all([bd, novel])
    db.flush()
    db.add_all(
        [
            Item(
                item_id="API-BD-1",
                bibliographic_record_id=bd.id,
                shelf_location="BD-A",
                call_number="785",
                status="available",
                loanable=True,
                condition="good",
            ),
            Item(
                item_id="API-BD-2",
                bibliographic_record_id=bd.id,
                shelf_location="BD-B",
                status="on_loan",
                loanable=True,
                condition="good",
            ),
            Item(
                item_id="API-NOVEL",
                bibliographic_record_id=novel.id,
                shelf_location="NOVEL",
                status="available",
                loanable=True,
                condition="good",
                acquisition_date=date(date.today().year - 2, 1, 1),
            ),
        ]
    )
    db.commit()
    from src.bcd_api.services.report.usage_snapshot import refresh_usage_snapshot

    assert refresh_usage_snapshot(db)["available"] is True
    bd_id = bd.id
    db.close()

    app = FastAPI()
    app.include_router(router)

    def override_get_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, bd_id
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()
        from src.bcd_api.services.report.usage_snapshot import close_usage_analytics_engines

        close_usage_analytics_engines()


def test_usage_report_and_facets_can_be_scoped_to_selected_barcodes(usage_api_client):
    client, _ = usage_api_client
    selected_barcode = "API-BD-1"

    report = client.get(
        "/reports/usage",
        params=[
            ("group_by", "item"),
            ("report_period", "all"),
            ("scope_barcodes", selected_barcode),
        ],
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["summary"]["filtered_copy_count"] == 1
    assert body["summary"]["filtered_title_count"] == 1
    assert {group["item_id"] for group in body["groups"]} == {selected_barcode}

    facets = client.get(
        "/reports/usage-facets/shelf",
        params=[("report_period", "all"), ("scope_barcodes", selected_barcode)],
    )
    assert facets.status_code == 200, facets.text
    assert {option["label"] for option in facets.json()["options"]} == {"BD-A"}

    exported = client.post(
        "/reports/usage/export",
        json={
            "group_by": "item",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "scope_barcodes": [selected_barcode],
            "columns": ["label", "copy_count"],
            "headers": ["Barcode", "Copies"],
        },
    )
    assert exported.status_code == 200, exported.text
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert rows == [["Barcode", "Copies"], [selected_barcode, "1"]]


def test_legacy_usage_get_filters_are_rejected_instead_of_ignored(usage_api_client):
    client, _ = usage_api_client

    for path, legacy_filter in (
        ("/reports/usage", {"shelf": "BD-A"}),
        ("/reports/usage/comparison", {"loan_count_min": 2}),
        ("/reports/usage-facets/shelf", {"condition": "damaged"}),
    ):
        response = client.get(path, params=legacy_filter)
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "unsupported_usage_query_parameter"
        assert response.json()["detail"]["parameters"] == list(legacy_filter)


def test_usage_missing_publication_year_range_requires_and_accepts_or(usage_api_client):
    client, _ = usage_api_client
    valid = client.get(
        "/reports/usage",
        params={
            "report_period": "all",
            "cql": 'dc.date within "2000 2020" OR bcd.missingPublicationYear = true',
        },
    )
    invalid = client.get(
        "/reports/usage",
        params={
            "report_period": "all",
            "cql": 'dc.date within "2000 2020" AND bcd.missingPublicationYear = true',
        },
    )

    assert valid.status_code == 200, valid.text
    assert valid.json()["summary"]["filtered_copy_count"] == 3
    assert invalid.status_code == 422, invalid.text


def test_usage_api_contract_and_cross_filtered_facets(usage_api_client):
    client, _ = usage_api_client
    response = client.get(
        "/reports/usage",
        params=[
            ("group_by", "shelf"),
            ("report_period", "all"),
            ("cql", 'dc.type == "Bande dessinée"'),
        ],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["filtered_copy_count"] == 2
    assert {row["key"] for row in body["groups"]} == {"bd-a", "bd-b"}
    assert body["attribution"]["basis"] == "current_loanable_collection"
    assert body["snapshot"]["available"] is True
    assert body["source"] == "snapshot"
    assert "current_metadata" in body["warnings"]
    assert "history_completeness_unknown" in body["warnings"]

    facets = client.get(
        "/reports/usage-facets/shelf",
        params={"cql": 'dc.type == "Bande dessinée"'},
    )
    assert facets.status_code == 200, facets.text
    assert {row["label"]: row["copy_count"] for row in facets.json()["options"]} == {
        "BD-A": 1,
        "BD-B": 1,
    }
    server_choice_facets = client.get(
        "/reports/usage-facets/shelf",
        params={"report_period": "all", "cql": 'cql.serverChoice = "Comics"'},
    )
    assert server_choice_facets.status_code == 200, server_choice_facets.text
    assert {row["label"] for row in server_choice_facets.json()["options"]} == {"BD-A", "BD-B"}
    medium_type_self_filter = client.get(
        "/reports/usage-facets/medium_type",
        params={"report_period": "all", "cql": 'dc.type == "Bande dessinée"'},
    )
    assert medium_type_self_filter.status_code == 200, medium_type_self_filter.text
    assert {row["label"] for row in medium_type_self_filter.json()["options"]} == {
        "Bande dessinée",
        "Livre",
    }
    grouped_text_facets = client.get(
        "/reports/usage-facets/shelf",
        params={
            "report_period": "all",
            "cql": 'dc.title any "Comics" AND dc.title any "volume"',
        },
    )
    assert grouped_text_facets.status_code == 200, grouped_text_facets.text
    assert {row["label"] for row in grouped_text_facets.json()["options"]} == {"BD-A", "BD-B"}
    excluded_author_cql = 'dc.type == "Bande dessinée" AND dc.creator <> "A. Author"'
    author_facets = client.get(
        "/reports/usage-facets/author",
        params={"cql": excluded_author_cql},
    )
    not_author_facets = client.get(
        "/reports/usage-facets/author",
        params={"cql": 'dc.type == "Bande dessinée" NOT dc.creator == "A. Author"'},
    )
    assert author_facets.status_code == not_author_facets.status_code == 200
    assert author_facets.json()["options"] == []
    assert not_author_facets.json()["options"] == []
    title_facets = client.get(
        "/reports/usage-facets/shelf",
        params={"report_period": "all", "facet_metric": "title_count"},
    )
    assert title_facets.status_code == 200, title_facets.text
    assert {row["label"]: row["facet_value"] for row in title_facets.json()["options"]} == {
        "BD-A": 1.0,
        "BD-B": 1.0,
        "NOVEL": 1.0,
    }
    invalid_facet_metric = client.get(
        "/reports/usage-facets/shelf", params={"facet_metric": "unknown"}
    )
    assert invalid_facet_metric.status_code == 422
    language_facets = client.get(
        "/reports/usage-facets/language",
        params={"cql": 'dc.language == "fr"'},
    )
    condition_facets = client.get(
        "/reports/usage-facets/condition",
        params={"cql": 'bcd.condition == "good"'},
    )
    age_filtered = client.get(
        "/reports/usage",
        params=[
            ("group_by", "title"),
            ("cql", "bcd.readerAge == 30 OR bcd.readerAge == 45"),
        ],
    )
    age_facets = client.get("/reports/usage-facets/reader_age")
    assert age_filtered.status_code == 200, age_filtered.text
    assert age_facets.status_code == 200, age_facets.text
    assert age_facets.json()["field"] == "reader_age"
    scoped_facets = client.get(
        "/reports/usage-facets/medium_type",
        params={
            "report_period": "last_30_days",
            "group_by": "title",
            "cql": "stats.loanCount >= 1",
        },
    )
    assert (
        language_facets.status_code
        == condition_facets.status_code
        == scoped_facets.status_code
        == 200
    )
    assert language_facets.json()["field"] == "language"
    assert condition_facets.json()["field"] == "condition"
    publication_year_facets = client.get(
        "/reports/usage-facets/publication_year",
        params={"cql": 'dc.date within "2021 2025"'},
    )
    acquisition_year_facets = client.get(
        "/reports/usage-facets/acquisition_year",
        params={"cql": 'bcd.acquired within "2021-01-01 2025-12-31"'},
    )
    assert publication_year_facets.status_code == acquisition_year_facets.status_code == 200
    assert publication_year_facets.json()["field"] == "publication_year"
    assert acquisition_year_facets.json()["field"] == "acquisition_year"
    never_borrowed = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": "stats.loanCountAll <= 0",
        },
    )
    assert never_borrowed.status_code == 200, never_borrowed.text
    assert never_borrowed.json()["summary"]["filtered_copy_count"] == 3
    missing_years = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": "bcd.missingPublicationYear == true AND bcd.missingAcquisitionDate == true",
        },
    )
    assert missing_years.status_code == 200, missing_years.text
    period_scoped_never_borrowed = client.get(
        "/reports/usage",
        params={
            "report_period": "last_365_days",
            "cql": "stats.loanCountAll <= 0",
        },
    )
    assert period_scoped_never_borrowed.status_code == 200, period_scoped_never_borrowed.text
    assert period_scoped_never_borrowed.json()["period"]["name"] == "last_365_days"
    assert period_scoped_never_borrowed.json()["summary"]["loan_count"] == 0
    searched = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'cql.serverChoice all "ecole"',
        },
    )
    exact_barcode = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'bcd.barcode exact "API-BD-1"',
        },
    )
    searched_facet = client.get(
        "/reports/usage-facets/shelf",
        params={"cql": 'bcd.barcode exact "API-BD-1"'},
    )
    assert searched.status_code == exact_barcode.status_code == 200
    assert searched.json()["groups"][0]["label"] == "Comics volume"
    assert exact_barcode.json()["groups"][0]["copy_count"] == 1
    assert {option["label"] for option in searched_facet.json()["options"]} == {"BD-A"}
    assert (
        client.get(
            "/reports/usage",
            params={"report_period": "all", "cql": 'cql.serverChoice all "absent"'},
        ).json()["groups"]
        == []
    )


def test_acquisition_year_facets_include_unreported_dates(usage_api_client):
    client, _ = usage_api_client
    db_generator = client.app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        db.connection().exec_driver_sql(
            "UPDATE item SET acquisition_date = '' WHERE item_id = ?", ("API-BD-1",)
        )
        db.commit()
        from src.bcd_api.services.report.usage_snapshot import refresh_usage_snapshot

        assert refresh_usage_snapshot(db)["available"] is True
    finally:
        db_generator.close()

    response = client.get("/reports/usage-facets/acquisition_year", params={"report_period": "all"})

    assert response.status_code == 200, response.text
    missing = next(
        option for option in response.json()["options"] if option["key"] == "__missing__"
    )
    assert missing["label"] is None
    assert missing["copy_count"] == 2

    report = client.get("/reports/usage", params={"report_period": "all"})
    assert report.status_code == 200, report.text
    assert report.json()["coverage"]["acquisition_date"]["missing_copy_count"] == 2

    date_filtered = client.get(
        "/reports/usage",
        params={
            "report_period": "all",
            "cql": "bcd.missingAcquisitionDate == true",
        },
    )
    assert date_filtered.status_code == 200, date_filtered.text
    assert date_filtered.json()["summary"]["filtered_copy_count"] == 2
    assert date_filtered.json()["coverage"]["acquisition_date"]["missing_copy_count"] == 2


def test_missing_language_facet_can_be_selected(usage_api_client):
    client, _ = usage_api_client

    facets = client.get("/reports/usage-facets/language", params={"report_period": "all"})
    assert facets.status_code == 200, facets.text
    missing = next(option for option in facets.json()["options"] if option["key"] == "__missing__")
    assert missing["copy_count"] == 1

    cql_filtered = client.get(
        "/reports/usage",
        params={"report_period": "all", "cql": 'dc.language == "__missing__"'},
    )
    assert cql_filtered.status_code == 200, cql_filtered.text
    assert cql_filtered.json()["summary"]["filtered_copy_count"] == 1

    missing_level = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": 'bcd.level == "__missing__"',
        },
    )
    assert missing_level.status_code == 200, missing_level.text
    assert [group["item_id"] for group in missing_level.json()["groups"]] == ["API-NOVEL"]


def test_usage_cql_compile_restores_ui_facet_values(usage_api_client):
    client, _ = usage_api_client

    compiled = client.post(
        "/reports/usage/cql/compile",
        json={
            "cql": (
                '(bcd.shelf == "BD" OR bcd.shelf == "CP") '
                'AND dc.type == "Bande dessinée" '
                'AND dc.language == "__missing__" '
                'AND bcd.condition == "__missing__"'
            )
        },
    )

    assert compiled.status_code == 200, compiled.text
    assert compiled.json()["shelf"] == ["BD", "CP"]
    assert compiled.json()["medium_type"] == ["Bande dessinée"]
    assert compiled.json()["language"] == "__missing__"
    assert compiled.json()["condition"] == "__missing__"


def test_usage_rotation_histogram_and_range_filter_are_part_of_the_unified_contract(
    usage_api_client,
):
    client, _ = usage_api_client

    full = client.get("/reports/usage", params={"group_by": "title", "report_period": "all"})
    filtered = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": "stats.rotation > 0.1",
        },
    )
    invalid_bounds = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "cql": "stats.rotation > 3 AND stats.rotation < 2",
        },
    )
    invalid_grouping = client.get(
        "/reports/usage",
        params={"group_by": "shelf", "cql": "stats.rotation > 1"},
    )
    metric_filtered = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": "stats.copyCount >= 2",
        },
    )
    overlapping = client.get(
        "/reports/usage",
        params={"group_by": "author", "cql": "stats.loanCount >= 1"},
    )
    metric_export = client.post(
        "/reports/usage/export",
        json={
            "group_by": "title",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "cql": "stats.copyCount >= 2",
            "columns": ["label", "copy_count"],
            "headers": ["Title", "Copies"],
        },
    )

    assert full.status_code == filtered.status_code == metric_filtered.status_code == 200
    assert metric_export.status_code == 200, metric_export.text
    assert full.json()["rotation_histogram"] == [{"bin": 0, "title_count": 2, "overflow": False}]
    assert full.json()["metric_histograms"]["copy_count"]["value_count"] == 2
    assert filtered.json()["groups"] == []
    assert filtered.json()["summary"]["filtered_title_count"] == 0
    assert metric_filtered.json()["summary"]["filtered_copy_count"] == 2
    assert overlapping.status_code == 422
    assert invalid_bounds.status_code == invalid_grouping.status_code == 422
    assert list(csv.reader(io.StringIO(metric_export.content.decode("utf-8-sig")))) == [
        ["Title", "Copies"],
        ["Comics volume", "2"],
    ]


def test_crew_score_distribution_range_and_exports_use_unified_contract(usage_api_client):
    client, _ = usage_api_client

    report = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "sort_by": "crew_score",
            "cql": "bcd.crewScore >= 4 AND bcd.crewScore <= 4",
        },
    )
    unfiltered_score_sort = client.get(
        "/reports/usage",
        params={"group_by": "item", "report_period": "all", "sort_by": "crew_score"},
    )
    distribution = client.get(
        "/reports/usage-facets/crew_score",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": "bcd.crewScore >= 4 AND bcd.crewScore <= 4",
        },
    )
    comparison = client.get(
        "/reports/usage/comparison",
        params={
            "group_by": "item",
            "cql": "bcd.crewScore >= 4 AND bcd.crewScore <= 4",
        },
    )
    export = client.post(
        "/reports/usage/export",
        json={
            "group_by": "item",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "cql": "bcd.crewScore >= 4 AND bcd.crewScore <= 4",
            "columns": ["label", "title", "crew_score"],
            "headers": ["Item", "Title", "CREW score"],
        },
    )
    comparison_export = client.post(
        "/reports/usage/comparison/export",
        json={
            "group_by": "item",
            "sort_by": "label",
            "direction": "asc",
            "cql": "bcd.crewScore >= 4 AND bcd.crewScore <= 4",
            "columns": ["label", "title", "current"],
            "headers": ["Item", "Title", "Current loans"],
        },
    )
    invalid_group = client.get(
        "/reports/usage",
        params={"group_by": "title", "cql": "bcd.crewScore >= 4"},
    )

    assert (
        report.status_code
        == unfiltered_score_sort.status_code
        == distribution.status_code
        == comparison.status_code
        == 200
    )
    assert export.status_code == comparison_export.status_code == 200
    assert invalid_group.status_code == 422
    assert [(row["label"], row["title"], row["crew_score"]) for row in report.json()["groups"]] == [
        ("API-NOVEL", "Novel", 4)
    ]
    assert [(option["key"], option["copy_count"]) for option in distribution.json()["options"]] == [
        ("2", 2),
        ("4", 1),
    ]
    assert {group["label"] for group in comparison.json()["groups"]} == {"API-NOVEL"}
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig"))))
    assert rows == [["Item", "Title", "CREW score"], ["API-NOVEL", "Novel", "4"]]
    comparison_rows = list(csv.reader(io.StringIO(comparison_export.content.decode("utf-8-sig"))))
    assert comparison_rows == [["Item", "Title", "Current loans"], ["API-NOVEL", "Novel", "0"]]


def test_usage_crews_selections_use_the_unified_grid_contract(usage_api_client):
    client, _ = usage_api_client

    low_circulation = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "last_730_days",
            "cql": "stats.loanCount730d <= 2",
        },
    )
    facet = client.get(
        "/reports/usage-facets/medium_type",
        params={
            "group_by": "item",
            "report_period": "last_730_days",
            "cql": "stats.loanCount730d <= 2",
        },
    )
    invalid_group = client.get(
        "/reports/usage",
        params={"group_by": "invalid", "cql": "stats.loanCount730d <= 2"},
    )
    export = client.post(
        "/reports/usage/export",
        json={
            "group_by": "item",
            "report_period": "last_730_days",
            "cql": "stats.loanCount730d <= 2",
            "sort_by": "label",
            "direction": "asc",
            "columns": ["label", "copy_count", "loan_count"],
            "headers": ["Barcode", "Copies", "Loans"],
        },
    )

    assert low_circulation.status_code == facet.status_code == export.status_code == 200
    assert {row["label"] for row in low_circulation.json()["groups"]} == {
        "API-BD-1",
        "API-BD-2",
        "API-NOVEL",
    }
    assert {option["copy_count"] for option in facet.json()["options"]} == {1, 2}
    assert invalid_group.status_code == 422
    assert "API-BD-1" in export.text


def test_usage_level_is_available_for_grouping_filtering_facets_and_export(
    usage_api_client,
):
    client, _ = usage_api_client
    grouped = client.get("/reports/usage", params={"group_by": "level", "report_period": "all"})
    filtered = client.get(
        "/reports/usage",
        params=[
            ("group_by", "level"),
            ("report_period", "all"),
            ("cql", 'bcd.level == "CP"'),
        ],
    )
    facets = client.get("/reports/usage-facets/level")
    export = client.post(
        "/reports/usage/export",
        json={
            "group_by": "level",
            "report_period": "all",
            "cql": 'bcd.level == "CP"',
            "sort_by": "label",
            "direction": "asc",
            "headers": [f"Column {index}" for index in range(8)],
        },
    )
    selected_export = client.post(
        "/reports/usage/export",
        json={
            "group_by": "level",
            "report_period": "all",
            "cql": 'bcd.level == "CP"',
            "sort_by": "label",
            "direction": "asc",
            "columns": ["rank", "label", "copy_count", "loan_count"],
            "headers": ["Rank", "Level", "Copies", "Loans"],
        },
    )

    assert grouped.status_code == 200, grouped.text
    groups = {row["key"]: row for row in grouped.json()["groups"]}
    assert (groups["cp"]["copy_count"], groups["cp"]["loan_count"]) == (2, 0)
    assert groups["__missing__"]["label"] is None
    assert grouped.json()["coverage"]["level"]["missing_copy_count"] == 1
    assert filtered.json()["summary"]["filtered_copy_count"] == 2
    assert facets.status_code == 200, facets.text
    assert {option["key"] for option in facets.json()["options"]} == {"cp", "__missing__"}
    assert export.status_code == 200, export.text
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig"))))
    assert [row[0] for row in rows[1:]] == ["CP"]
    assert selected_export.status_code == 200, selected_export.text
    selected_rows = list(csv.reader(io.StringIO(selected_export.content.decode("utf-8-sig"))))
    assert selected_rows[0] == ["Rank", "Level", "Copies", "Loans"]
    assert selected_rows[1] == ["1", "CP", "2", "0"]


def test_usage_comparison_api_returns_bounded_dates_and_support_groups(usage_api_client):
    client, _ = usage_api_client
    response = client.get(
        "/reports/usage/comparison",
        params=[("cql", 'dc.type == "Bande dessinée"')],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["current_period"]["direction"] == "through_observation"
    assert body["previous_period"]["direction"] == "same_calendar_dates_previous_year"
    assert body["current"]["loan_count"] == 0
    assert body["current"]["used_copy_count"] == 0
    assert body["previous"]["used_title_count"] == 0
    assert "history_completeness_unknown" in body["warnings"]
    searched_comparison = client.get(
        "/reports/usage/comparison",
        params={"group_by": "title", "cql": 'cql.serverChoice all "ecole"'},
    )
    assert searched_comparison.status_code == 200, searched_comparison.text
    assert [group["label"] for group in searched_comparison.json()["groups"]] == ["Comics volume"]

    grid = client.get(
        "/reports/usage/comparison",
        params={
            "group_by": "title",
            "cql": 'dc.type == "Bande dessinée"',
            "limit": 1,
        },
    )
    assert grid.status_code == 200, grid.text
    grid_body = grid.json()
    assert grid_body["group_by"] == "title"
    assert grid_body["pagination"] == {"limit": 1, "offset": 0, "total": 1}
    assert grid_body["groups"][0]["label"] == "Comics volume"
    assert grid_body["groups"][0]["current"]["copy_count"] == 2
    assert grid_body["groups"][0]["previous"]["copy_count"] == 2

    copy_grid = client.get(
        "/reports/usage",
        params={"group_by": "item", "report_period": "all"},
    )
    assert copy_grid.status_code == 200, copy_grid.text
    assert copy_grid.json()["group_by"] == "item"
    assert all(group["copy_count"] == 1 for group in copy_grid.json()["groups"])
    borrowed_grid = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": "stats.loanCount >= 1",
        },
    )
    assert borrowed_grid.status_code == 200, borrowed_grid.text
    scarce_grid = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": "stats.copyCount <= 2 AND stats.loanCount >= 1",
        },
    )
    assert scarce_grid.status_code == 200, scarce_grid.text
    borrowed_comparison = client.get(
        "/reports/usage/comparison",
        params={
            "group_by": "item",
            "report_period": "custom",
            "start_date": "2025-01-01",
            "end_date": "2025-01-31",
            "comparison_mode": "custom",
            "previous_start_date": "2024-01-01",
            "previous_end_date": "2024-01-31",
            "cql": "stats.loanCountAll >= 1",
        },
    )
    assert borrowed_comparison.status_code == 200, borrowed_comparison.text

    custom = client.get(
        "/reports/usage/comparison",
        params={
            "report_period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "comparison_mode": "custom",
            "previous_start_date": "2023-01-01",
            "previous_end_date": "2023-01-31",
            "sort_by": "loan_change",
            "direction": "desc",
        },
    )
    reference_filtered = client.get(
        "/reports/usage/comparison",
        params={
            "group_by": "title",
            "report_period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "comparison_mode": "custom",
            "previous_start_date": "2023-01-01",
            "previous_end_date": "2023-01-31",
            "cql": "stats.loanCountAll <= 0 AND bcd.missingPublicationYear == true AND bcd.missingAcquisitionDate == true",
        },
    )
    incomplete = client.get(
        "/reports/usage/comparison",
        params={
            "report_period": "custom",
            "comparison_mode": "custom",
            "start_date": "2024-01-01",
        },
    )
    export_headers = [f"Column {index}" for index in range(7)]
    export = client.post(
        "/reports/usage/comparison/export",
        json={
            "group_by": "title",
            "sort_by": "loan_change",
            "direction": "desc",
            "cql": 'dc.type == "Bande dessinée" AND cql.serverChoice all "ecole"',
            "metadata": [["=Period A", "2024-01-01..2024-01-31"]],
            "columns": ["rank", "label", "current", "loan_change"],
            "headers": export_headers[:4],
        },
    )

    assert custom.status_code == 200, custom.text
    custom_body = custom.json()
    assert custom_body["current_period"]["start_date"] == "2024-01-01"
    assert custom_body["current_period"]["end_date"] == "2024-01-31"
    assert custom_body["previous_period"]["start_date"] == "2023-01-01"
    assert custom_body["previous_period"]["end_date"] == "2023-01-31"
    assert custom_body["sort_by"] == "loan_change"
    assert reference_filtered.status_code == 200, reference_filtered.text
    assert "selection" not in reference_filtered.json()
    assert "selection_reference" not in reference_filtered.json()
    assert incomplete.status_code == 422
    assert export.status_code == 200, export.text
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig"))))
    assert rows[0] == ["'=Period A", "2024-01-01..2024-01-31"]
    assert rows[1] == export_headers[:4]


def test_optional_comparison_period_contract_and_export(usage_api_client):
    client, _ = usage_api_client
    same_period = client.get(
        "/reports/usage/comparison",
        params={
            "group_by": "title",
            "report_period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "comparison_mode": "same_period_last_year",
        },
    )
    assert same_period.status_code == 200, same_period.text
    same_period_body = same_period.json()
    assert same_period_body["current_period"]["start_date"] == "2024-01-01"
    assert same_period_body["previous_period"]["start_date"] == "2023-01-01"
    assert same_period_body["previous_period"]["end_date"] == "2023-01-31"
    comparison_group = same_period_body["groups"][0]
    assert "loan_share" in comparison_group["current"]
    assert "relative_use" not in comparison_group["previous"]

    custom_period_b = client.post(
        "/reports/usage/comparison/export",
        json={
            "group_by": "title",
            "sort_by": "label",
            "direction": "asc",
            "report_period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "comparison_mode": "custom",
            "previous_start_date": "2022-10-01",
            "previous_end_date": "2022-10-31",
            "columns": ["rank", "label", "loan_count", "rotation"],
            "headers": ["Rank", "Title", "Loans", "Rotation"],
        },
    )
    assert custom_period_b.status_code == 200, custom_period_b.text
    rows = list(csv.reader(io.StringIO(custom_period_b.content.decode("utf-8-sig"))))
    assert rows[0] == ["Rank", "Title", "Loans", "Rotation"]
    assert [row[1] for row in rows[1:]] == ["Comics volume", "Novel"]
    assert all("A: " in row[2] and "B − A:" in row[2] for row in rows[1:])


def test_usage_comparison_reuses_snapshot_status_for_both_period_reports(
    usage_api_client, monkeypatch
):
    client, _ = usage_api_client
    from src.bcd_api.services import report as report_service

    original = report_service.get_usage_snapshot_status
    calls = []

    def counted(db, **params):
        calls.append(params)
        return original(db, **params)

    monkeypatch.setattr(report_service, "get_usage_snapshot_status", counted)
    response = client.get(
        "/reports/usage/comparison",
        params={
            "group_by": "title",
            "report_period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "comparison_mode": "same_period_last_year",
        },
    )

    assert response.status_code == 200, response.text
    assert calls == [{}]


def test_usage_comparison_export_requests_all_groups_in_one_service_call(
    usage_api_client, monkeypatch
):

    client, _ = usage_api_client
    from src.bcd_api.services import report as report_service

    original = report_service.get_usage_comparison
    calls = []

    def counted(db, **params):
        calls.append(params)
        return original(db, **params)

    monkeypatch.setattr(report_service, "get_usage_comparison", counted)
    response = client.post(
        "/reports/usage/comparison/export",
        json={
            "group_by": "title",
            "sort_by": "label",
            "direction": "asc",
            "report_period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "comparison_mode": "same_period_last_year",
            "columns": ["label", "loan_change"],
            "headers": ["Title", "Loan change"],
        },
    )

    assert response.status_code == 200, response.text
    assert len(calls) == 1
    assert calls[0]["limit"] is None
    assert calls[0]["offset"] == 0


def test_usage_csv_export_is_complete_utf8_and_spreadsheet_safe(usage_api_client):
    client, _ = usage_api_client
    headers = [f"Column {index}" for index in range(8)]

    response = client.post(
        "/reports/usage/export",
        json={
            "group_by": "title",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "metadata": [["Période", "Été"], ["Note", "=2+2"]],
            "headers": headers,
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="collection-usage.csv"' in response.headers["content-disposition"]
    assert response.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[:2] == [["Période", "Été"], ["Note", "'=2+2"]]
    assert rows[2] == headers
    assert len(rows) == 5
    assert {row[0] for row in rows[3:]} == {"Comics volume", "Novel"}


def test_usage_csv_export_accepts_every_selectable_column(usage_api_client):
    client, _ = usage_api_client
    usage_columns = [
        "title_count",
        "copy_count",
        "loan_count",
        "rotation",
        "loan_share",
        "holdings_share",
        "inactive_proportion",
        "title",
        "condition",
        "shelf_location",
        "acquisition_date",
        "last_inventoried_at",
        "publication_year",
        "crew_score",
    ]
    columns = ["rank", "label", *usage_columns]
    headers = [f"Column {index}" for index in range(len(columns))]

    response = client.post(
        "/reports/usage/export",
        json={
            "group_by": "item",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "columns": columns,
            "headers": headers,
        },
    )

    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[0] == headers
    assert all(len(row) == len(columns) for row in rows)

    comparison_columns = [
        "rank",
        "label",
        "title",
        "title_count",
        "copy_count",
        "current",
        "previous",
        "loan_change",
    ]
    comparison_headers = [f"Column {index}" for index in range(len(comparison_columns))]
    comparison_response = client.post(
        "/reports/usage/comparison/export",
        json={
            "group_by": "item",
            "sort_by": "label",
            "direction": "asc",
            "columns": comparison_columns,
            "headers": comparison_headers,
        },
    )

    assert comparison_response.status_code == 200, comparison_response.text
    comparison_rows = list(csv.reader(io.StringIO(comparison_response.content.decode("utf-8-sig"))))
    assert comparison_rows[0] == comparison_headers
    assert all(len(row) == len(comparison_columns) for row in comparison_rows)


def test_usage_csv_export_applies_rotation_range_before_export(usage_api_client):
    client, _ = usage_api_client

    response = client.post(
        "/reports/usage/export",
        json={
            "group_by": "title",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "cql": "stats.rotation > 0.1",
            "columns": ["rank", "label", "rotation"],
            "headers": ["Rank", "Title", "Rotation"],
        },
    )

    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows == [["Rank", "Title", "Rotation"]]


def test_usage_csv_export_includes_results_beyond_500_groups(usage_api_client):
    client, _ = usage_api_client
    session_generator = client.app.dependency_overrides[get_db]()
    session = next(session_generator)
    try:
        records = [
            BibliographicRecord(
                title=f"Export title {index:04d}",
                authors="[]",
                medium_type="Livre",
            )
            for index in range(501)
        ]
        session.add_all(records)
        session.flush()
        session.add_all(
            [
                Item(
                    item_id=f"EXPORT-{index:04d}",
                    bibliographic_record_id=record.id,
                    status="available",
                    loanable=True,
                    condition="good",
                )
                for index, record in enumerate(records)
            ]
        )
        session.commit()
    finally:
        session_generator.close()

    refresh = client.post("/reports/usage/refresh")
    assert refresh.status_code == 200, refresh.text

    response = client.post(
        "/reports/usage/export",
        json={
            "group_by": "title",
            "report_period": "all",
            "sort_by": "label",
            "direction": "asc",
            "columns": ["rank", "label"],
            "headers": ["Rank", "Title"],
        },
    )

    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[0] == ["Rank", "Title"]
    assert len(rows) == 504
    assert rows[-1] == ["503", "Novel"]
    assert len({row[1] for row in rows[1:]}) == 503

    comparison_response = client.post(
        "/reports/usage/comparison/export",
        json={
            "group_by": "title",
            "sort_by": "label",
            "direction": "asc",
            "columns": ["rank", "label"],
            "headers": ["Rank", "Title"],
        },
    )

    assert comparison_response.status_code == 200, comparison_response.text
    comparison_rows = list(csv.reader(io.StringIO(comparison_response.content.decode("utf-8-sig"))))
    assert comparison_rows[0] == ["Rank", "Title"]
    assert len(comparison_rows) == 504
    assert comparison_rows[-1] == ["503", "Novel"]
    assert len({row[1] for row in comparison_rows[1:]}) == 503


def test_usage_cql_restores_missing_facets_and_uses_exact_not_equal(usage_api_client):
    client, _ = usage_api_client

    missing_language = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": 'dc.language == "__missing__"',
        },
    )
    assert missing_language.status_code == 200, missing_language.text
    assert [group["item_id"] for group in missing_language.json()["groups"]] == ["API-NOVEL"]

    exact_not_equal = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": 'bcd.shelf == "BD-A" NOT bcd.shelf == "BD"',
        },
    )
    assert exact_not_equal.status_code == 200, exact_not_equal.text
    assert [group["item_id"] for group in exact_not_equal.json()["groups"]] == ["API-BD-1"]

    repeated_any = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": 'dc.description any "école" AND dc.description any "chien"',
        },
    )
    assert repeated_any.status_code == 200, repeated_any.text
    assert repeated_any.json()["groups"] == []

    repeated_server_choice = client.get(
        "/reports/usage",
        params={
            "group_by": "item",
            "report_period": "all",
            "cql": 'cql.serverChoice = "Comics" AND cql.serverChoice = "Novel"',
        },
    )
    assert repeated_server_choice.status_code == 200, repeated_server_choice.text
    assert repeated_server_choice.json()["groups"] == []


def test_usage_cql_compile_endpoint_accepts_new_text_indexes(usage_api_client):
    client, _ = usage_api_client

    response = client.post(
        "/reports/usage/cql/compile",
        json={"cql": 'dc.publisher any "Éditions jeunesse"'},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"search_fields_any": {"publisher": ["Éditions jeunesse"]}}

    exact_response = client.post(
        "/reports/usage/cql/compile",
        json={"cql": 'dc.contributor exact "Camille Artiste"'},
    )

    assert exact_response.status_code == 200, exact_response.text
    assert exact_response.json() == {"search_fields_exact": {"contributor": ["Camille Artiste"]}}
    insensitive_response = client.post(
        "/reports/usage/cql/compile",
        json={"cql": 'dc.creator = "ponti"'},
    )
    assert insensitive_response.status_code == 200, insensitive_response.text
    assert insensitive_response.json() == {"search_fields_all": {"creator": ["ponti"]}}
    strict_range = client.post(
        "/reports/usage/cql/compile",
        json={"cql": "stats.rotation > 2"},
    )
    assert strict_range.status_code == 200, strict_range.text
    assert strict_range.json()["_cql_strict_bounds"] == {
        "rotation_min": {"relation": ">", "value": 2.0}
    }


def test_usage_cql_compile_endpoint_accepts_hybrid_search_input(usage_api_client):
    client, _ = usage_api_client

    schema = client.get("/reports/usage/cql/schema")
    assert schema.status_code == 200, schema.text
    assert schema.json()["barcodePrefixes"] == ["."]

    free_text = client.post(
        "/reports/usage/cql/compile",
        json={"cql": "Chien pourri"},
    )
    assert free_text.status_code == 200, free_text.text
    assert free_text.json() == {"search": "Chien pourri"}

    mixed_search = client.post(
        "/reports/usage/cql/compile",
        json={"cql": "Chien pourri AND titre = livre"},
    )
    assert mixed_search.status_code == 200, mixed_search.text
    assert mixed_search.json() == {
        "search": "Chien pourri",
        "search_fields_all": {"title": ["livre"]},
    }

    numeric_text = client.post(
        "/reports/usage/cql/compile",
        json={"cql": 'cql.serverChoice any "1984" OR cql.serverChoice any "orwell"'},
    )
    assert numeric_text.status_code == 200, numeric_text.text
    assert numeric_text.json() == {
        "search_any_groups": [{"relation": "any", "values": ["1984", "orwell"]}]
    }

    unsupported_cql = client.post(
        "/reports/usage/cql/compile",
        json={"cql": "auteur = Ponti OR titre = X"},
    )
    assert unsupported_cql.status_code == 422

    free_text_report = client.get(
        "/reports/usage",
        params={"group_by": "title", "report_period": "all", "cql": "Comics"},
    )
    assert free_text_report.status_code == 200, free_text_report.text
    assert [group["label"] for group in free_text_report.json()["groups"]] == ["Comics volume"]

    combined_report = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": "titre = Comics AND statut = disponible",
        },
    )
    assert combined_report.status_code == 200, combined_report.text
    assert combined_report.json()["summary"]["filtered_copy_count"] == 1

    filtered_facet = client.get(
        "/reports/usage-facets/medium_type",
        params={"report_period": "all", "cql": "Comics"},
    )
    assert filtered_facet.status_code == 200, filtered_facet.text
    assert [option["key"] for option in filtered_facet.json()["options"]] == ["bande dessinée"]

    barcode_batch = client.post(
        "/reports/usage/cql/compile",
        json={"cql": ".101\n.102"},
    )
    assert barcode_batch.status_code == 200, barcode_batch.text
    assert barcode_batch.json() == {"barcode_constraints": [["101", "102"]]}

    long_batch = [f".{index}" for index in range(1000)]
    long_cql = f'bcd.barcode any {json.dumps(" ".join(long_batch))}'
    long_response = client.post(
        "/reports/usage/cql/compile",
        json={"cql": long_cql},
    )
    assert long_response.status_code == 200, long_response.text
    assert len(long_response.json()["barcode_constraints"][0]) == 1000


def test_usage_api_applies_uniform_text_relations_and_separate_subtitle_index(
    usage_api_client,
):
    client, _ = usage_api_client

    insensitive = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.title = "comics volume"',
        },
    )
    assert insensitive.status_code == 200, insensitive.text
    assert [group["label"] for group in insensitive.json()["groups"]] == ["Comics volume"]

    partial = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.title = "comics"',
        },
    )
    assert partial.status_code == 200, partial.text
    assert [group["label"] for group in partial.json()["groups"]] == ["Comics volume"]

    sensitive = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.title exact "comics volume"',
        },
    )
    assert sensitive.status_code == 200, sensitive.text
    assert sensitive.json()["groups"] == []

    exact_author = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.creator == "A. Author"',
        },
    )
    assert exact_author.status_code == 200, exact_author.text
    assert [group["label"] for group in exact_author.json()["groups"]] == ["Comics volume"]

    wrong_case_author = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.creator == "a. author"',
        },
    )
    assert wrong_case_author.status_code == 200, wrong_case_author.text
    assert wrong_case_author.json()["groups"] == []

    exact_facet = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.type == "Bande dessinée"',
        },
    )
    assert exact_facet.status_code == 200, exact_facet.text
    assert [group["label"] for group in exact_facet.json()["groups"]] == ["Comics volume"]

    repeated_exact_facet = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": ('dc.type == "Bande dessinée" ' 'AND dc.type exact "Bande dessinée"'),
        },
    )
    assert repeated_exact_facet.status_code == 200, repeated_exact_facet.text
    assert [group["label"] for group in repeated_exact_facet.json()["groups"]] == ["Comics volume"]

    combined_relations = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.type = "bande dessinee" AND dc.type == "Bande dessinée"',
        },
    )
    assert combined_relations.status_code == 200, combined_relations.text
    assert [group["label"] for group in combined_relations.json()["groups"]] == ["Comics volume"]

    subtitle = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.subtitle all "magical classroom"',
        },
    )
    assert subtitle.status_code == 200, subtitle.text
    assert [group["label"] for group in subtitle.json()["groups"]] == ["Comics volume"]

    title_does_not_match_subtitle = client.get(
        "/reports/usage",
        params={
            "group_by": "title",
            "report_period": "all",
            "cql": 'dc.title exact "A magical classroom"',
        },
    )
    assert title_does_not_match_subtitle.status_code == 200
    assert title_does_not_match_subtitle.json()["groups"] == []

    for cql in (
        'dc.type = "Bande dessinée" NOT dc.creator = "A. Author"',
        'dc.type = "Bande dessinée" AND dc.creator <> "A. Author"',
    ):
        author_facet = client.get(
            "/reports/usage-facets/author",
            params={"report_period": "all", "cql": cql},
        )
        assert author_facet.status_code == 200, author_facet.text
        assert "A. Author" not in {option["label"] for option in author_facet.json()["options"]}


def test_concurrent_usage_refreshes_are_serialized(usage_api_client, monkeypatch):
    client, _ = usage_api_client
    from src.bcd_api.services.report import usage_snapshot

    original = usage_snapshot._build_snapshot
    guard = Lock()
    active = 0
    maximum_active = 0

    def tracked_build(*args, **kwargs):
        nonlocal active, maximum_active
        with guard:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.05)
        try:
            return original(*args, **kwargs)
        finally:
            with guard:
                active -= 1

    monkeypatch.setattr(usage_snapshot, "_build_snapshot", tracked_build)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(lambda _index: client.post("/reports/usage/refresh"), range(2))
        )

    assert [response.status_code for response in responses] == [200, 200]
    assert maximum_active == 1


def test_failed_usage_refresh_preserves_the_published_snapshot(usage_api_client, monkeypatch):
    client, _ = usage_api_client
    from src.bcd_api.services import report as report_service

    monkeypatch.setattr(
        report_service,
        "refresh_usage_snapshot",
        lambda _db: {"available": True, "state": "error"},
    )
    refresh = client.post("/reports/usage/refresh")
    report = client.get("/reports/usage", params={"report_period": "all"})

    assert refresh.status_code == 503
    assert report.status_code == 200, report.text
    assert report.json()["snapshot"]["available"] is True
    assert report.json()["source"] == "snapshot"


@pytest.mark.parametrize(
    ("service_method", "path", "params"),
    [
        ("get_usage_report", "/reports/usage", {"report_period": "all"}),
        ("get_usage_comparison", "/reports/usage/comparison", {}),
        ("get_usage_facet_options", "/reports/usage-facets/shelf", {}),
    ],
)
def test_usage_routes_map_snapshot_races_to_service_unavailable(
    usage_api_client, monkeypatch, service_method, path, params
):
    client, _ = usage_api_client
    from src.bcd_api.services import report as report_service

    def snapshot_disappeared(*_args, **_kwargs):
        raise RuntimeError("The published usage analytics database is unavailable")

    monkeypatch.setattr(report_service, service_method, snapshot_disappeared)
    response = client.get(path, params=params)

    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]


def test_usage_routes_require_a_published_snapshot(usage_api_client, monkeypatch):
    client, _ = usage_api_client
    from src.bcd_api.services import report as report_service

    monkeypatch.setattr(
        report_service,
        "get_usage_snapshot_status",
        lambda _db: {"available": False},
    )

    report = client.get("/reports/usage", params={"report_period": "all"})
    facet = client.get("/reports/usage-facets/shelf")

    assert report.status_code == facet.status_code == 409
    assert report.json()["detail"]["code"] == "analytics_refresh_required"
    assert facet.json()["detail"]["code"] == "analytics_refresh_required"


def test_usage_routes_validate_periods(usage_api_client):
    client, _ = usage_api_client
    bad_period = client.get(
        "/reports/usage",
        params={"report_period": "custom", "start_date": "2026-12-01", "end_date": "2026-11-30"},
    )
    assert bad_period.status_code == 422


def test_custom_report_period_requires_valid_dates(usage_api_client):
    client, _ = usage_api_client
    missing_dates = client.get("/reports/usage", params={"report_period": "custom"})
    reversed_dates = client.get(
        "/reports/usage",
        params={
            "report_period": "custom",
            "start_date": "2024-02-02",
            "end_date": "2024-02-01",
        },
    )

    assert missing_dates.status_code == 422
    assert reversed_dates.status_code == 422


def test_retired_analytical_report_routes_are_not_exposed(usage_api_client):
    client, _ = usage_api_client
    retired_get_routes = (
        "/reports/never-borrowed",
        "/reports/most-borrowed",
        "/reports/collection-stats",
        "/reports/collection-value",
        "/reports/acquisition-cohort",
        "/reports/usage/drilldown",
    )

    for path in retired_get_routes:
        assert client.get(path).status_code == 404
    assert "/reports/usage/drilldown" not in client.get("/openapi.json").json()["paths"]
    assert client.post("/reports/collection-value/export", json={}).status_code == 404
    assert client.post("/reports/acquisition-cohort/export", json={}).status_code == 404
