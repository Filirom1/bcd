"""Integration tests for grouped collection-usage reports."""

import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from src.bcd_api.core.config import settings as app_settings
from src.bcd_api.core.database import Base
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.borrower import Borrower
from src.bcd_api.models.circulation import CirculationTransaction
from src.bcd_api.models.class_model import Class
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.services.circulation.history import (
    circulation_history_subquery,
    has_archived_transactions,
    loan_counts_by_item,
)
from src.bcd_api.services.report import (
    get_usage_comparison,
    get_usage_facet_options,
    get_usage_report,
)
from src.bcd_api.services.report.periods import previous_year_window, resolve_report_period
from src.bcd_api.services.report.usage._common import _authors, _snapshot_filter_clause
from src.bcd_api.services.report.usage.cql import compile_hybrid_usage_cql, compile_usage_cql
from src.bcd_api.services.report.usage.report import _metric_histograms


@pytest.fixture
def db_session(tmp_path, monkeypatch):
    """Use file-backed SQLite so the independent analytics database can publish snapshots."""
    database_path = tmp_path / "usage-tests.sqlite"
    analytics_path = tmp_path / "usage-tests-analytics.sqlite"
    monkeypatch.setattr(app_settings, "analytics_database_url", f"sqlite:///{analytics_path}")
    engine = create_engine(
        f"sqlite:///{database_path}",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    db.add(SystemSettings(id=1))
    db.commit()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()
        from src.bcd_api.services.report.usage_snapshot import close_usage_analytics_engines

        close_usage_analytics_engines()


@pytest.fixture(autouse=True)
def refresh_snapshot_for_service_reports(db_session, monkeypatch):
    """Publish test data before direct service calls, mirroring the explicit refresh route."""
    from functools import wraps

    from src.bcd_api.services.report.usage_snapshot import refresh_usage_snapshot

    for name in ("get_usage_report", "get_usage_comparison", "get_usage_facet_options"):
        original = globals()[name]

        @wraps(original)
        def refresh_then_call(db, *args, _original=original, **kwargs):
            db.commit()
            refresh_usage_snapshot(db)
            return _original(db, *args, **kwargs)

        monkeypatch.setitem(globals(), name, refresh_then_call)


def _record(
    db,
    title,
    *,
    authors,
    collection,
    medium_type="Bande dessinée",
    audience="child",
    level=None,
    description=None,
):
    record = BibliographicRecord(
        title=title,
        authors=json.dumps(authors, ensure_ascii=False),
        collection=collection,
        medium_type=medium_type,
        level=level,
        target_audience=audience,
        publication_year=2020,
        language="fr",
        description=description,
    )
    db.add(record)
    db.flush()
    return record


def test_usage_search_matches_accent_insensitive_text_and_exact_barcode(db_session):
    borrower = _borrower(db_session)
    record = _record(
        db_session,
        "L'École des sorciers",
        authors=["J. K. Rowling"],
        collection="Série magique",
        description="Un résumé des aventures à Poudlard.",
    )
    _copy(db_session, borrower, record, "CODE-42", "Rayon A")
    db_session.commit()

    for query in ("ecole", "poudlard", "rowling", "série magique"):
        result = get_usage_report(db_session, group_by="title", report_period="all", search=query)
        assert [group["label"] for group in result["groups"]] == ["L'École des sorciers"]

    barcode_result = get_usage_report(
        db_session, group_by="title", report_period="all", search="CODE-42"
    )
    assert [group["label"] for group in barcode_result["groups"]] == ["L'École des sorciers"]
    assert (
        get_usage_report(db_session, group_by="title", report_period="all", search="ecole absente")[
            "groups"
        ]
        == []
    )
    with pytest.raises(ValueError, match="at most 200"):
        get_usage_report(db_session, group_by="title", report_period="all", search="x" * 201)


def test_usage_cql_any_searches_specific_notice_and_item_fields(db_session):
    target = _record(
        db_session,
        "Le grand chat",
        authors=["Élodie Martin"],
        collection="Histoires",
    )
    target.publisher = "Éditions du Mystère"
    target.isbn = "isbn:9780000000000"
    target.level = "CP"
    target.illustrators = json.dumps(["Camille Artiste", "Léa dessin"], ensure_ascii=False)
    target.keywords = json.dumps(["animaux fantastiques"], ensure_ascii=False)
    target.subtitle = "Une aventure"
    target.language = "École"
    target_item = _copy(db_session, None, target, "cql-any-1", "Jeunesse")
    target_item.call_number = "800.000"
    target_item.funding_source = "Aide de la commune"

    decoy = _record(
        db_session,
        "Mystère ailleurs",
        authors=["Jean Dupont"],
        collection="Romans",
        medium_type="Livre",
    )
    decoy.publisher = "Autre maison"
    decoy.publication_year = None
    decoy_item = _copy(db_session, None, decoy, "cql-any-2", "Adultes")
    decoy_item.acquisition_date = None
    decoy_item.call_number = "999.000"
    decoy.illustrators = json.dumps(["Camille Artiste invitée"], ensure_ascii=False)
    decoy_item.funding_source = "Aide de la commune nouvelle"
    db_session.commit()

    def query(cql):
        return get_usage_report(
            db_session,
            group_by="title",
            report_period="all",
            sort_by="label",
            direction="asc",
            **compile_usage_cql(cql),
        )

    assert [group["label"] for group in query('dc.publisher any "mystère absent"')["groups"]] == [
        "Le grand chat"
    ]
    assert [
        group["label"] for group in query('dc.publisher exact "Éditions du Mystère"')["groups"]
    ] == ["Le grand chat"]
    assert [
        group["label"] for group in query('dc.publisher = "editions du mystere"')["groups"]
    ] == ["Le grand chat"]
    assert [group["label"] for group in query('dc.publisher = "Éditions du"')["groups"]] == [
        "Le grand chat"
    ]
    assert query('dc.publisher exact "Éditions du"')["groups"] == []
    assert [group["label"] for group in query('dc.creator = "elodie martin"')["groups"]] == [
        "Le grand chat"
    ]
    assert [group["label"] for group in query('dc.creator = "elodie"')["groups"]] == [
        "Le grand chat"
    ]
    assert [group["label"] for group in query('dc.creator exact "Élodie Martin"')["groups"]] == [
        "Le grand chat"
    ]
    assert query('dc.creator exact "elodie martin"')["groups"] == []
    assert [group["label"] for group in query('dc.contributor = "camille artiste"')["groups"]] == [
        "Le grand chat",
        "Mystère ailleurs",
    ]
    assert [
        group["label"] for group in query('dc.contributor exact "Camille Artiste"')["groups"]
    ] == ["Le grand chat"]
    assert [
        group["label"] for group in query('bcd.fundingSource = "aide de la commune"')["groups"]
    ] == ["Le grand chat", "Mystère ailleurs"]
    assert [
        group["label"] for group in query('bcd.fundingSource exact "Aide de la commune"')["groups"]
    ] == ["Le grand chat"]
    assert [group["label"] for group in query('dc.title = "le grand chat"')["groups"]] == [
        "Le grand chat"
    ]
    assert [group["label"] for group in query('dc.title = "chat"')["groups"]] == ["Le grand chat"]
    assert [group["label"] for group in query('dc.title exact "Le grand chat"')["groups"]] == [
        "Le grand chat"
    ]
    assert query('dc.title exact "le grand chat"')["groups"] == []
    assert query('dc.title exact "Une aventure"')["groups"] == []
    assert query('dc.title any "aventure"')["groups"] == []
    assert [group["label"] for group in query('dc.subtitle exact "Une aventure"')["groups"]] == [
        "Le grand chat"
    ]
    assert [
        group["label"] for group in query('cql.serverChoice = "editions du mystere"')["groups"]
    ] == ["Le grand chat"]
    assert [
        group["label"] for group in query('cql.serverChoice exact "Éditions du Mystère"')["groups"]
    ] == ["Le grand chat"]
    assert query('cql.serverChoice exact "éditions du Mystère"')["groups"] == []
    assert query('cql.serverChoice any "available"')["groups"] == []
    assert [
        group["label"]
        for group in get_usage_report(
            db_session,
            group_by="title",
            report_period="all",
            language="ÉCOLE",
        )["groups"]
    ] == ["Le grand chat"]
    assert [group["label"] for group in query('dc.creator <> "elodie"')["groups"]] == [
        "Mystère ailleurs"
    ]
    assert (
        query('dc.type = "Livre" NOT dc.creator = "Jean"')["groups"]
        == query('dc.type = "Livre" AND dc.creator <> "Jean"')["groups"]
        == []
    )
    assert [group["label"] for group in query('dc.type <> "Bande dessinée"')["groups"]] == [
        "Mystère ailleurs"
    ]
    assert [group["label"] for group in query("dc.date <> 2020")["groups"]] == ["Mystère ailleurs"]
    assert [group["label"] for group in query('bcd.acquired <> "2020-01-01"')["groups"]] == [
        "Mystère ailleurs"
    ]
    assert [group["label"] for group in query("bcd.missingPublicationYear <> false")["groups"]] == [
        "Mystère ailleurs"
    ]
    assert [group["label"] for group in query("bcd.missingAcquisitionDate <> false")["groups"]] == [
        "Mystère ailleurs"
    ]
    assert [group["label"] for group in query('bcd.level <> "__missing__"')["groups"]] == [
        "Le grand chat"
    ]
    assert [group["label"] for group in query("stats.loanCount <> 1")["groups"]] == [
        "Le grand chat",
        "Mystère ailleurs",
    ]
    assert [group["label"] for group in query('dc.creator any "elodie absente"')["groups"]] == [
        "Le grand chat"
    ]
    assert [group["label"] for group in query('dc.subtitle any "aventure absente"')["groups"]] == [
        "Le grand chat"
    ]
    assert query('dc.title all "aventure absente"')["groups"] == []
    assert [group["label"] for group in query('bcd.callNumber any "800 999"')["groups"]] == [
        "Le grand chat",
        "Mystère ailleurs",
    ]
    assert [group["label"] for group in query('cql.serverChoice any "800.000"')["groups"]] == [
        "Le grand chat"
    ]
    publisher_search = compile_usage_cql('dc.publisher any "mystère absent"')["search_fields_any"]
    facet = get_usage_facet_options(
        db_session,
        "medium_type",
        search_fields_any=publisher_search,
        report_period="all",
    )
    assert {option["label"] for option in facet["options"]} == {"Bande dessinée"}
    comparison = get_usage_comparison(
        db_session,
        group_by="title",
        search_fields_any=publisher_search,
        sort_by="label",
        direction="asc",
    )
    assert [group["label"] for group in comparison["groups"]] == ["Le grand chat"]
    publisher_exact = compile_usage_cql('dc.publisher exact "Éditions du Mystère"')[
        "search_fields_exact"
    ]
    exact_facet = get_usage_facet_options(
        db_session,
        "medium_type",
        search_fields_exact=publisher_exact,
        report_period="all",
    )
    assert {option["label"] for option in exact_facet["options"]} == {"Bande dessinée"}
    exact_comparison = get_usage_comparison(
        db_session,
        group_by="title",
        search_fields_exact=publisher_exact,
        sort_by="label",
        direction="asc",
    )
    assert [group["label"] for group in exact_comparison["groups"]] == ["Le grand chat"]
    exact_and_groups = compile_usage_cql(
        'cql.serverChoice exact "Le grand chat" AND ' 'cql.serverChoice exact "Éditions du Mystère"'
    )["search_any_groups"]
    exact_and_report = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        search_any_groups=exact_and_groups,
        sort_by="label",
        direction="asc",
    )
    assert [group["label"] for group in exact_and_report["groups"]] == ["Le grand chat"]
    for cql in (
        'dc.type = "Bande dessinée" NOT dc.creator = "Élodie Martin"',
        'dc.type = "Bande dessinée" AND dc.creator <> "Élodie Martin"',
    ):
        excluded_author_facet = get_usage_facet_options(
            db_session,
            "author",
            report_period="all",
            **compile_usage_cql(cql),
        )
        assert "Élodie Martin" not in {
            option["label"] for option in excluded_author_facet["options"]
        }


def _copy(db, borrower, record, barcode, shelf, loan_dates=(), *, condition="good"):
    item = Item(
        item_id=barcode,
        bibliographic_record_id=record.id,
        shelf_location=shelf,
        status="available",
        loanable=True,
        condition=condition,
        acquisition_date=date(2020, 1, 1),
    )
    db.add(item)
    db.flush()
    for borrowed_at in loan_dates:
        db.add(
            CirculationTransaction(
                borrower_id=borrower.id,
                item_id=item.id,
                bibliographic_record_id=record.id,
                checkout_date=datetime.combine(borrowed_at, datetime.min.time()),
                due_date=borrowed_at + timedelta(days=14),
                return_date=datetime.combine(borrowed_at + timedelta(days=7), datetime.min.time()),
            )
        )
    return item


def test_usage_facet_cql_matches_casefolded_facet_keys_without_changing_typed_exact(
    db_session,
):
    record = _record(
        db_session,
        "Faceted title",
        authors=[],
        collection="Test",
    )
    _copy(db_session, None, record, "FACET-1", "BD-A")
    _copy(db_session, None, record, "FACET-2", "bd-a")
    db_session.commit()

    facet_result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        **compile_usage_cql('bcd.shelf ==/ignorecase "BD-A"'),
    )
    exact_result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        **compile_usage_cql('bcd.shelf == "BD-A"'),
    )

    assert facet_result["groups"][0]["copy_count"] == 2
    assert exact_result["groups"][0]["copy_count"] == 1


def test_usage_cql_requires_each_repeated_text_condition_without_double_counting_loans(
    db_session,
):
    borrower = _borrower(db_session)
    target = _record(
        db_session,
        "Two subjects",
        authors=["Ponti", "Claude"],
        collection="Test",
    )
    target.keywords = json.dumps(["chat", "chien"])
    _copy(
        db_session,
        borrower,
        target,
        "SUBJECT-1",
        "A",
        [date(2026, 1, 5), date(2026, 2, 5)],
    )
    decoy = _record(
        db_session,
        "One subject",
        authors=["Ponti", "Claude"],
        collection="Test",
    )
    decoy.keywords = json.dumps(["chat"])
    _copy(db_session, None, decoy, "SUBJECT-2", "A")
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        sort_by="label",
        **compile_usage_cql(
            "sujet == chat AND sujet == chien AND auteur = Ponti AND auteur = Claude"
        ),
    )

    assert [group["label"] for group in result["groups"]] == ["Two subjects"]
    assert result["summary"]["filtered_copy_count"] == 1
    assert result["summary"]["loan_count"] == 2


def test_usage_cql_or_year_equalities_select_only_the_listed_years(db_session):
    for year, title in ((2010, "Year 2010"), (2012, "Year 2012"), (2015, "Year 2015")):
        record = _record(db_session, title, authors=[], collection="Years")
        record.publication_year = year
        _copy(db_session, None, record, f"YEAR-{year}", "A")
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        sort_by="label",
        direction="asc",
        **compile_usage_cql("dc.date = 2010 OR dc.date = 2015"),
    )

    assert [group["label"] for group in result["groups"]] == ["Year 2010", "Year 2015"]


def test_usage_hybrid_boolean_operators_search_across_notice_fields(db_session):
    for title, author, item_id in (
        ("Chat livre", "Chien", "BOOL-1"),
        ("Chat seul", "Autre auteur", "BOOL-2"),
        ("Autre", "Chien", "BOOL-3"),
    ):
        record = _record(db_session, title, authors=[author], collection="Boolean")
        _copy(db_session, None, record, item_id, "A")
    db_session.commit()

    def labels(query):
        result = get_usage_report(
            db_session,
            group_by="title",
            report_period="all",
            sort_by="label",
            **compile_hybrid_usage_cql(query),
        )
        return {group["label"] for group in result["groups"]}

    assert labels("chat AND chien") == {"Chat livre"}
    assert labels("chat OR chien") == {"Chat livre", "Chat seul", "Autre"}
    assert labels("chat NOT chien") == {"Chat seul"}


def test_usage_not_excludes_hyphenated_isbn10_ending_in_x(db_session):
    excluded = _record(db_session, "ISBN test target", authors=[], collection="Identifiers")
    excluded.isbn = "isbn:207061275X"
    _copy(db_session, None, excluded, "ISBN-X-1", "A")
    included = _record(db_session, "ISBN test other", authors=[], collection="Identifiers")
    _copy(db_session, None, included, "ISBN-X-2", "A")
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        sort_by="label",
        **compile_usage_cql('dc.title all "ISBN test" NOT dc.identifier == "2-07-061275-X"'),
    )

    assert [group["label"] for group in result["groups"]] == ["ISBN test other"]


def _borrower(db):
    borrower = Borrower(
        borrower_id="usage-test",
        first_name="Test",
        last_name="Reader",
        full_name="Test Reader",
        role="student",
        active=True,
    )
    db.add(borrower)
    db.flush()
    return borrower


def test_reader_age_facet_uses_age_at_checkout_and_filters_title_usage(db_session, monkeypatch):
    school_class = Class(name="CM2", average_age=10)
    db_session.add(school_class)
    db_session.flush()
    borrower = _borrower(db_session)
    borrower.class_id = school_class.id
    record = _record(db_session, "Age-tested title", authors=[], collection="Age")
    reference_day = date.today()
    try:
        checkout_day = reference_day.replace(year=reference_day.year - 2)
    except ValueError:
        checkout_day = reference_day.replace(year=reference_day.year - 2, day=28)
    _copy(db_session, borrower, record, "age-tested-copy", "Shelf", [checkout_day])
    _copy(db_session, borrower, record, "age-idle-copy", "Shelf", [])
    db_session.commit()

    age_eight = get_usage_report(
        db_session, group_by="title", report_period="all", loan_count_min=1, reader_age=[8]
    )
    age_nine = get_usage_report(
        db_session, group_by="title", report_period="all", loan_count_min=1, reader_age=[9]
    )
    age_options = get_usage_facet_options(db_session, "reader_age", report_period="all")

    from src.bcd_api.services.report import usage_snapshot

    statements = []
    original_connection = usage_snapshot.usage_analytics_connection

    @contextmanager
    def recording_connection(db):
        with original_connection(db) as connection:
            if connection is None:
                yield None
                return

            class RecordingConnection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                def exec_driver_sql(self, statement, *args, **kwargs):
                    statements.append(statement)
                    return connection.exec_driver_sql(statement, *args, **kwargs)

            yield RecordingConnection()

    monkeypatch.setattr(usage_snapshot, "usage_analytics_connection", recording_connection)

    assert age_eight["summary"]["loan_count"] == 1
    assert age_eight["summary"]["filtered_copy_count"] == 2
    assert [group["label"] for group in age_eight["groups"]] == ["Age-tested title"]
    shelf_options = get_usage_facet_options(
        db_session,
        "shelf",
        report_period="custom",
        start_date=checkout_day,
        end_date=checkout_day,
        reader_age=[8],
    )
    assert [(option["key"], option["copy_count"]) for option in shelf_options["options"]] == [
        ("shelf", 1)
    ]
    assert not any("CREATE TEMP TABLE bcd_usage_custom_facts" in sql for sql in statements)
    assert age_nine["summary"]["loan_count"] == 0
    assert age_nine["groups"] == []
    assert [(option["key"], option["copy_count"]) for option in age_options["options"]] == [
        ("8", 1)
    ]
    # The report does not impose a hard-coded upper-age limit.
    assert (
        get_usage_report(db_session, group_by="title", report_period="all", reader_age=[30])[
            "summary"
        ]["loan_count"]
        == 0
    )


def test_usage_groups_series_and_calculates_pooled_rotation(db_session):
    borrower = _borrower(db_session)
    series_one = _record(
        db_session, "Volume 1", authors=["A. Author"], collection="Saga", audience="child"
    )
    series_two = _record(
        db_session, "Volume 2", authors=["A. Author"], collection=" saga ", audience="child"
    )
    _copy(db_session, borrower, series_one, "usage-1", "BD", [date(2025, 1, 10)] * 3)
    _copy(db_session, borrower, series_two, "usage-2", "BD", [date(2025, 1, 11)])
    _copy(db_session, borrower, series_two, "usage-3", "BD", [])
    db_session.commit()

    result = get_usage_report(
        db_session, group_by="collection", report_period="all", sort_by="rotation"
    )

    assert result["summary"]["filtered_copy_count"] == 3
    assert result["summary"]["loan_count"] == 4
    assert result["groups"][0]["key"] == "saga"
    assert result["groups"][0]["copy_count"] == 3
    assert result["groups"][0]["loan_count"] == 4
    assert result["groups"][0]["rotation"] == 4 / 3
    assert result["groups"][0]["loan_share"] == 1
    assert result["groups"][0]["holdings_share"] == 1
    assert result["groups"][0]["inactive_copy_count"] == 1
    assert "collection_semantics" in result["warnings"]


def test_title_rotation_range_filters_before_summary_sort_and_pagination(db_session):
    borrower = _borrower(db_session)
    first = _record(db_session, "Rotation two", authors=[], collection="Series")
    second = _record(db_session, "Rotation three", authors=[], collection="Series")
    inactive = _record(db_session, "No loans", authors=[], collection="Series")
    _copy(db_session, borrower, first, "rotation-two-a", "Shelf", [date(2025, 1, 1)] * 4)
    _copy(db_session, borrower, first, "rotation-two-b", "Shelf", [])
    _copy(db_session, borrower, second, "rotation-three", "Shelf", [date(2025, 1, 1)] * 3)
    _copy(db_session, borrower, inactive, "rotation-zero", "Shelf", [])
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        sort_by="loans",
        rotation_min=2.5,
        limit=1,
    )

    assert [(row["label"], row["rotation"]) for row in result["groups"]] == [("Rotation three", 3)]
    assert result["pagination"]["total"] == 1
    assert result["summary"]["filtered_title_count"] == 1
    assert result["summary"]["filtered_copy_count"] == 1
    assert result["summary"]["loan_count"] == 3
    assert result["groups"][0]["loan_share"] == 1
    assert result["rotation_histogram"] == [
        {"bin": 0, "title_count": 1, "overflow": False},
        {"bin": 2, "title_count": 1, "overflow": False},
        {"bin": 3, "title_count": 1, "overflow": False},
    ]


def test_snapshot_filter_clause_uses_requested_alias_for_missing_values():
    where_sql, parameters = _snapshot_filter_clause(
        {"author": {"__missing__"}},
        publication_year_min=None,
        publication_year_max=None,
        acquired_from=None,
        acquired_to=None,
        language=None,
        condition=None,
        include_missing_publication_year=True,
        alias="r",
    )

    assert "json_array_length(r.author_pairs_json) = 0" in where_sql
    assert "(r.publication_year IS NULL OR 0)" in where_sql
    assert "f.author_pairs_json" not in where_sql
    assert "f.publication_year" not in where_sql
    assert parameters == ()


def test_snapshot_filter_clause_unions_missing_years_with_the_requested_range():
    where_sql, parameters = _snapshot_filter_clause(
        {},
        publication_year_min=2000,
        publication_year_max=2001,
        acquired_from=None,
        acquired_to=None,
        language=None,
        condition=None,
        include_missing_publication_year=True,
        alias="r",
    )

    assert (
        "(r.publication_year IS NULL OR (r.publication_year >= ? AND r.publication_year <= ?))"
        in where_sql
    )
    assert parameters == (2000, 2001)


def test_rotation_scope_rebuilds_snapshot_filters_for_its_alias(db_session):
    borrower = _borrower(db_session)
    record = _record(db_session, "Alias scope rotation", authors=[], collection="Series")
    _copy(db_session, borrower, record, "alias-known", "Alias Shelf", [date(2025, 1, 1)] * 3)
    missing_date = _copy(db_session, borrower, record, "alias-unknown", "Alias Shelf", [])
    missing_date.acquisition_date = None
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        shelf=["Alias Shelf"],
        search="Alias scope",
        acquired_from=date(2020, 1, 1),
        rotation_min=1.5,
    )

    assert [row["label"] for row in result["groups"]] == ["Alias scope rotation"]
    assert result["summary"]["missing_acquisition_date_count"] == 1


def test_rotation_range_requires_title_grouping_and_valid_bounds(db_session):
    with pytest.raises(ValueError, match="title grouping"):
        get_usage_report(db_session, group_by="shelf", rotation_min=1)
    with pytest.raises(ValueError, match="rotation range"):
        get_usage_report(db_session, rotation_min=3, rotation_max=2)


def test_metric_histogram_provides_value_bounds_and_counts():
    histogram = _metric_histograms([{"copy_count": value} for value in (1, 2, 3, 4)])

    assert histogram["copy_count"]["bins"] == [
        {"start": 1, "end": 2.5, "count": 2},
        {"start": 2.5, "end": 4, "count": 2},
    ]


def test_usage_metric_ranges_filter_group_rows_and_return_distributions(db_session):
    borrower = _borrower(db_session)
    low = _record(db_session, "Low use", authors=[], collection="Low")
    high = _record(db_session, "High use", authors=[], collection="High")
    _copy(db_session, borrower, low, "metric-low", "Shelf", [date(2025, 1, 1)])
    _copy(db_session, borrower, high, "metric-high-a", "Shelf", [date(2025, 1, 1)] * 3)
    _copy(db_session, borrower, high, "metric-high-b", "Shelf", [date(2025, 1, 1)] * 3)
    db_session.commit()

    full = get_usage_report(db_session, group_by="collection", report_period="all")
    filtered = get_usage_report(
        db_session,
        group_by="collection",
        report_period="all",
        copy_count_min=2,
        loan_count_min=6,
    )

    assert full["metric_histograms"]["copy_count"]["value_count"] == 2
    assert full["metric_histograms"]["copy_count"]["min_value"] == 1
    assert full["metric_histograms"]["copy_count"]["max_value"] == 2
    assert [group["label"] for group in filtered["groups"]] == ["High"]
    assert filtered["summary"]["filtered_copy_count"] == 2
    assert filtered["summary"]["loan_count"] == 6
    assert filtered["groups"][0]["loan_share"] == 1
    assert filtered["groups"][0]["holdings_share"] == 1


def test_metric_ranges_reject_invalid_bounds_and_overlapping_author_groups(db_session):
    with pytest.raises(ValueError, match="loan_share range"):
        get_usage_report(db_session, loan_share_min=0.8, loan_share_max=0.2)
    with pytest.raises(ValueError, match="author groups"):
        get_usage_report(db_session, group_by="author", copy_count_min=1)


def test_usage_rotation_pool_counts_within_each_group(db_session):
    borrower = _borrower(db_session)
    popular_small = _record(db_session, "Popular small", authors=[], collection="Popular")
    steady_large = _record(db_session, "Steady large", authors=[], collection="Steady")
    for index in range(2):
        _copy(
            db_session,
            borrower,
            popular_small,
            f"popular-{index}",
            "Shelf",
            [date(2025, 1, 1)] * 10,
        )
    for index in range(20):
        _copy(
            db_session, borrower, steady_large, f"steady-{index}", "Shelf", [date(2025, 1, 1)] * 2
        )
    db_session.commit()

    result = get_usage_report(
        db_session, group_by="collection", report_period="all", sort_by="rotation"
    )
    popular, steady = result["groups"]

    assert (popular["loan_count"], popular["copy_count"], popular["rotation"]) == (20, 2, 10)
    assert (steady["loan_count"], steady["copy_count"], steady["rotation"]) == (40, 20, 2)


def test_zero_loan_population_has_undefined_loan_share(db_session):
    record = _record(
        db_session, "Never checked out", authors=[], collection="Quiet", medium_type="Livre"
    )
    _copy(db_session, None, record, "zero-loan", "Shelf")
    db_session.commit()

    result = get_usage_report(db_session, group_by="collection", report_period="all")

    assert result["summary"]["loan_count"] == 0
    assert result["groups"][0]["loan_share"] is None
    assert result["groups"][0]["rotation"] == 0


def test_on_loan_and_on_hold_copies_remain_in_the_reference_population(db_session):
    record = _record(
        db_session, "Eligible statuses", authors=[], collection="Series", medium_type="Livre"
    )
    on_loan = _copy(db_session, None, record, "scope-on-loan", "Shelf")
    on_loan.status = "on_loan"
    on_hold = _copy(db_session, None, record, "scope-on-hold", "Shelf")
    on_hold.status = "on_hold"
    db_session.commit()

    result = get_usage_report(db_session, group_by="collection", report_period="all")

    assert result["summary"]["eligible_whole_collection_copy_count"] == 2
    assert result["summary"]["filtered_copy_count"] == 2
    assert result["groups"][0]["copy_count"] == 2


def test_usage_subset_filters_are_and_across_dimensions_and_or_within(db_session):
    borrower = _borrower(db_session)
    bd = _record(db_session, "BD", authors=["A. Author", "B, Writer"], collection="Saga")
    novel = _record(
        db_session, "Novel", authors=["A. Author"], collection="Saga", medium_type="Livre"
    )
    _copy(db_session, borrower, bd, "usage-4", "BD-A", [date(2025, 2, 1)])
    _copy(db_session, borrower, bd, "usage-5", "BD-B", [])
    _copy(db_session, borrower, novel, "usage-6", "Romans", [date(2025, 2, 2)] * 5)
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="collection",
        report_period="all",
        shelf=["BD-A", "BD-B"],
        medium_type=["Bande dessinée"],
        author=["a. author"],
    )

    assert result["summary"]["filtered_copy_count"] == 2
    assert result["summary"]["loan_count"] == 1
    assert result["groups"][0]["copy_count"] == 2


def test_author_groups_are_deduplicated_overlapping_and_exactly_filterable(db_session):
    borrower = _borrower(db_session)
    record = _record(
        db_session, "Joint work", authors=["A. Author", "A. Author", "B, Writer"], collection="Saga"
    )
    _copy(db_session, borrower, record, "usage-7", "BD", [date(2025, 3, 1), date(2025, 3, 2)])
    db_session.commit()

    result = get_usage_report(
        db_session, group_by="author", report_period="all", sort_by="label", direction="asc"
    )
    selected = get_usage_report(
        db_session, group_by="title", report_period="all", author=["B, Writer"]
    )

    assert [row["label"] for row in result["groups"]] == ["A. Author", "B, Writer"]
    assert all(row["copy_count"] == 1 and row["loan_count"] == 2 for row in result["groups"])
    assert all(row["loan_share"] is None for row in result["groups"])
    assert all(row["holdings_share"] is None for row in result["groups"])
    assert result["attribution"]["overlapping"] is True
    assert "author_overlap" in result["warnings"]
    assert selected["summary"]["filtered_copy_count"] == 1


def test_usage_includes_zero_loan_copies_and_observes_pagination(db_session):
    borrower = _borrower(db_session)
    for index, count in enumerate([0, 1, 2]):
        record = _record(
            db_session, f"Title {index}", authors=[], collection=None, medium_type="Livre"
        )
        _copy(
            db_session, borrower, record, f"usage-{8 + index}", "Shelf", [date(2025, 4, 1)] * count
        )
    db_session.commit()

    page = get_usage_report(
        db_session, group_by="title", report_period="all", sort_by="loans", direction="asc", limit=2
    )

    assert page["pagination"] == {"limit": 2, "offset": 0, "total": 3}
    assert [row["loan_count"] for row in page["groups"]] == [0, 1]
    assert page["summary"]["filtered_copy_count"] == 3
    assert page["groups"][0]["rotation"] == 0

    all_groups = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        sort_by="loans",
        direction="asc",
        limit=None,
    )
    assert len(all_groups["groups"]) == 3
    assert [row["rank"] for row in all_groups["groups"]] == [1, 2, 3]
    assert all_groups["pagination"]["total"] == 3


def test_focused_title_count_is_distinct_when_copies_span_shelves(db_session):
    record = _record(
        db_session, "Two-shelf title", authors=[], collection=None, medium_type="Livre"
    )
    _copy(db_session, None, record, "usage-18", "Shelf A")
    _copy(db_session, None, record, "usage-19", "Shelf B")
    db_session.commit()

    result = get_usage_report(db_session, group_by="shelf", report_period="all")

    assert result["summary"]["filtered_copy_count"] == 2
    assert result["summary"]["filtered_title_count"] == 1
    assert [group["title_count"] for group in result["groups"]] == [1, 1]


def test_usage_returns_stable_pages_beyond_legacy_500_title_limit(db_session):
    records = [
        BibliographicRecord(
            title=f"Title {index:04d}",
            authors="[]",
            collection=None,
            medium_type="Livre",
            target_audience="child",
            publication_year=2020,
            language="fr",
        )
        for index in range(503)
    ]
    db_session.add_all(records)
    db_session.flush()
    db_session.add_all(
        [
            Item(
                item_id=f"bulk-{index:04d}",
                bibliographic_record_id=record.id,
                shelf_location="Shelf",
                status="available",
                loanable=True,
                condition="good",
            )
            for index, record in enumerate(records)
        ]
    )
    db_session.commit()

    statement_count = 0

    def count_statement(*_args):
        nonlocal statement_count
        statement_count += 1

    engine = db_session.get_bind()
    event.listen(engine, "after_cursor_execute", count_statement)
    try:
        page = get_usage_report(
            db_session,
            group_by="title",
            report_period="all",
            sort_by="label",
            direction="asc",
            limit=100,
            offset=500,
        )
    finally:
        event.remove(engine, "after_cursor_execute", count_statement)

    assert statement_count <= 4
    assert page["pagination"]["total"] == 503
    assert page["summary"]["filtered_copy_count"] == 503
    assert [row["label"] for row in page["groups"]] == ["Title 0500", "Title 0501", "Title 0502"]
    assert [row["rank"] for row in page["groups"]] == [501, 502, 503]


def test_usage_facet_values_are_bounded_and_searchable(db_session):
    record = _record(db_session, "Saga", authors=["A. Author", "B, Writer"], collection="Saga")
    db_session.add(
        Item(
            item_id="usage-11",
            bibliographic_record_id=record.id,
            shelf_location="BD",
            status="available",
            loanable=True,
        )
    )
    db_session.commit()

    result = get_usage_facet_options(db_session, "author", search="b, w")

    assert result["total"] == 1
    assert result["options"] == [
        {"key": "b, writer", "label": "B, Writer", "copy_count": 1, "facet_value": 1.0}
    ]


def test_usage_facets_aggregate_the_active_report_metric(db_session):
    borrower = _borrower(db_session)
    saga_a = _record(db_session, "Saga A", authors=[], collection="Saga A")
    saga_b = _record(db_session, "Saga B", authors=[], collection="Saga B")
    _copy(db_session, borrower, saga_a, "metric-a-1", "Shelf A", [date(2025, 1, 1)] * 2)
    _copy(db_session, borrower, saga_a, "metric-a-2", "Shelf A")
    _copy(
        db_session,
        borrower,
        saga_b,
        "metric-b-1",
        "Shelf B",
        [date(2025, 1, 1)] * 3 + [date(2024, 1, 1)] * 2,
    )
    db_session.commit()

    default_values = get_usage_facet_options(db_session, "shelf", report_period="all")["options"]
    loan_values = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="loan_count"
    )["options"]
    top_loan_value = get_usage_facet_options(
        db_session,
        "shelf",
        report_period="all",
        facet_metric="loan_count",
        sort_by_metric=True,
        limit=1,
    )["options"]
    title_values = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="title_count"
    )["options"]
    rotation_values = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="rotation"
    )["options"]
    loan_share_values = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="loan_share"
    )["options"]
    holdings_share_values = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="holdings_share"
    )["options"]
    inactive_values = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="inactive_proportion"
    )["options"]
    previous_loan_values = get_usage_facet_options(
        db_session,
        "shelf",
        report_period="custom",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 3, 31),
        previous_start_date=date(2024, 1, 1),
        previous_end_date=date(2024, 3, 31),
        facet_metric="previous_loan_count",
    )["options"]
    loan_change_values = get_usage_facet_options(
        db_session,
        "shelf",
        report_period="custom",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 3, 31),
        previous_start_date=date(2024, 1, 1),
        previous_end_date=date(2024, 3, 31),
        facet_metric="loan_change",
    )["options"]

    assert {option["key"]: option["facet_value"] for option in default_values} == {
        "shelf a": 2.0,
        "shelf b": 1.0,
    }
    assert {option["key"]: option["facet_value"] for option in loan_values} == {
        "shelf a": 2.0,
        "shelf b": 5.0,
    }
    assert top_loan_value == [
        {"key": "shelf b", "label": "Shelf B", "copy_count": 1, "facet_value": 5.0}
    ]
    assert {option["key"]: option["facet_value"] for option in title_values} == {
        "shelf a": 1.0,
        "shelf b": 1.0,
    }
    assert {option["key"]: option["facet_value"] for option in rotation_values} == {
        "shelf a": 1.0,
        "shelf b": 5.0,
    }
    assert {option["key"]: option["facet_value"] for option in loan_share_values} == {
        "shelf a": 2 / 7,
        "shelf b": 5 / 7,
    }
    assert {option["key"]: option["facet_value"] for option in holdings_share_values} == {
        "shelf a": 2 / 3,
        "shelf b": 1 / 3,
    }
    assert {option["key"]: option["facet_value"] for option in inactive_values} == {
        "shelf a": 0.5,
        "shelf b": 0.0,
    }
    assert {option["key"]: option["facet_value"] for option in previous_loan_values} == {
        "shelf a": 0.0,
        "shelf b": 2.0,
    }
    assert {option["key"]: option["facet_value"] for option in loan_change_values} == {
        "shelf a": -2.0,
        "shelf b": -1.0,
    }
    assert {option["key"]: option["copy_count"] for option in loan_values} == {
        "shelf a": 2,
        "shelf b": 1,
    }


def test_usage_facet_metric_uses_one_snapshot_query(db_session, monkeypatch):
    record = _record(db_session, "Single scan", authors=[], collection="One")
    _copy(db_session, None, record, "single-scan", "Shelf")
    db_session.commit()

    from contextlib import contextmanager

    from src.bcd_api.services.report import usage_snapshot

    statements = []
    original_connection = usage_snapshot.usage_analytics_connection

    @contextmanager
    def recording_connection(db):
        with original_connection(db) as connection:

            class RecordingConnection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                def exec_driver_sql(self, statement, *args, **kwargs):
                    statements.append(statement)
                    return connection.exec_driver_sql(statement, *args, **kwargs)

            yield RecordingConnection()

    monkeypatch.setattr(usage_snapshot, "usage_analytics_connection", recording_connection)
    options = get_usage_facet_options(
        db_session, "shelf", report_period="all", facet_metric="loan_share"
    )

    assert len(statements) == 1
    assert "scope_totals AS" in statements[0]
    assert options["options"][0]["facet_value"] is None


def test_usage_crew_score_facet_uses_existing_formula(db_session):
    borrower = _borrower(db_session)
    documentary = _record(
        db_session,
        "Old damaged documentary",
        authors=[],
        collection=None,
        medium_type="Documentaire",
    )
    documentary.publication_year = 2010
    documentary_item = _copy(
        db_session, borrower, documentary, "crew-score-high", "Rayon A", condition="damaged"
    )
    documentary_item.acquisition_date = date.today() - timedelta(days=1500)

    comic = _record(db_session, "Recent comic", authors=[], collection=None)
    comic_item = _copy(db_session, borrower, comic, "crew-score-four", "Rayon B", [date.today()])
    comic_item.acquisition_date = date.today() - timedelta(days=1500)
    db_session.commit()

    all_items = get_usage_report(db_session, group_by="item", report_period="all")
    sorted_by_score = get_usage_report(
        db_session, group_by="item", report_period="all", sort_by="crew_score"
    )
    high_score = get_usage_report(
        db_session, group_by="item", report_period="all", crew_score_min=5
    )

    assert {row["label"] for row in all_items["groups"]} == {"crew-score-high", "crew-score-four"}
    assert all(row["crew_score"] is not None for row in all_items["groups"])
    assert [row["label"] for row in sorted_by_score["groups"]] == [
        "crew-score-high",
        "crew-score-four",
    ]
    assert [row["label"] for row in high_score["groups"]] == ["crew-score-high"]
    assert high_score["groups"][0]["crew_score"] >= 5


def test_crew_score_range_filters_items_and_score_facet_excludes_its_own_range(db_session):
    borrower = _borrower(db_session)
    documentary = _record(
        db_session,
        "Old damaged documentary",
        authors=[],
        collection=None,
        medium_type="Documentaire",
    )
    documentary.publication_year = 2010
    highest = _copy(db_session, borrower, documentary, "crew-range-high", "A", condition="damaged")
    highest.acquisition_date = date.today() - timedelta(days=1500)

    comic = _record(db_session, "Comic", authors=[], collection=None, medium_type="BD")
    middle = _copy(db_session, borrower, comic, "crew-range-middle", "B", [date.today()])
    middle.acquisition_date = date.today() - timedelta(days=1500)

    recent = _record(db_session, "Recent", authors=[], collection=None, medium_type="Livre")
    lowest = _copy(db_session, borrower, recent, "crew-range-low", "C")
    lowest.acquisition_date = date.today()
    db_session.commit()

    report = get_usage_report(
        db_session,
        group_by="item",
        report_period="all",
        crew_score_min=4,
        crew_score_max=8,
    )
    score_distribution = get_usage_facet_options(
        db_session, "crew_score", group_by="item", report_period="all", crew_score_min=4
    )
    filtered_mediums = get_usage_facet_options(
        db_session,
        "medium_type",
        group_by="item",
        report_period="all",
        crew_score_min=4,
        crew_score_max=8,
    )

    assert [(row["label"], row["crew_score"]) for row in report["groups"]] == [(middle.item_id, 4)]
    assert [(option["key"], option["copy_count"]) for option in score_distribution["options"]] == [
        ("2", 1),
        ("4", 1),
        ("9", 1),
    ]
    assert [(option["key"], option["copy_count"]) for option in filtered_mediums["options"]] == [
        ("bd", 1)
    ]


def test_crew_score_range_requires_item_grouping_and_valid_bounds(db_session):
    with pytest.raises(ValueError, match="item grouping"):
        get_usage_report(db_session, group_by="title", crew_score_min=4)
    with pytest.raises(ValueError, match="CREW score range"):
        get_usage_report(db_session, group_by="item", crew_score_min=7, crew_score_max=3)


def test_usage_low_circulation_uses_fixed_730_day_window(db_session):
    borrower = _borrower(db_session)
    record = _record(db_session, "Low activity", authors=[], collection=None)
    included = _copy(db_session, borrower, record, "crew-low-included", "A", [date.today()] * 2)
    _copy(db_session, borrower, record, "crew-low-excluded", "B", [date.today()] * 3)
    db_session.commit()

    result = get_usage_report(
        db_session, group_by="item", report_period="all", loan_count_730d_max=2
    )

    assert [row["label"] for row in result["groups"]] == [included.item_id]


def test_usage_damaged_old_requires_damaged_copy_older_than_three_years(db_session):
    record = _record(db_session, "Condition", authors=[], collection=None)
    old_damaged = _copy(db_session, None, record, "crew-damaged-old", "A", condition="damaged")
    old_damaged.acquisition_date = date.today() - timedelta(days=4 * 365)
    recent_damaged = _copy(
        db_session, None, record, "crew-damaged-recent", "B", condition="damaged"
    )
    recent_damaged.acquisition_date = date.today() - timedelta(days=2 * 365)
    old_good = _copy(db_session, None, record, "crew-good-old", "C")
    old_good.acquisition_date = date.today() - timedelta(days=4 * 365)
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="item",
        report_period="all",
        condition="damaged",
        acquired_to=date.today() - timedelta(days=3 * 365),
    )

    assert [row["label"] for row in result["groups"]] == [old_damaged.item_id]


def test_usage_never_inventoried_requires_missing_inventory_and_old_acquisition(db_session):
    record = _record(db_session, "Inventory", authors=[], collection=None)
    included = _copy(db_session, None, record, "crew-uninventoried", "A")
    included.acquisition_date = date.today() - timedelta(days=500)
    inventoried = _copy(db_session, None, record, "crew-inventoried", "B")
    inventoried.acquisition_date = date.today() - timedelta(days=500)
    inventoried.last_inventoried_at = datetime.now()
    recent = _copy(db_session, None, record, "crew-uninventoried-recent", "C")
    recent.acquisition_date = date.today() - timedelta(days=100)
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="item",
        report_period="all",
        only_missing_last_inventoried_at=True,
        acquired_to=date.today() - timedelta(days=366),
    )

    assert [row["label"] for row in result["groups"]] == [included.item_id]


def test_usage_duplicate_low_demand_requires_three_copies_and_average_below_two(db_session):
    borrower = _borrower(db_session)
    qualifies = _record(db_session, "Low demand duplicate", authors=[], collection=None)
    excludes = _record(db_session, "Average demand duplicate", authors=[], collection=None)
    for index, loans in enumerate((0, 1, 2)):
        _copy(
            db_session,
            borrower,
            qualifies,
            f"crew-duplicate-low-{index}",
            "A",
            [date.today()] * loans,
        )
        _copy(
            db_session,
            borrower,
            excludes,
            f"crew-duplicate-average-{index}",
            "B",
            [date.today()] * 2,
        )
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        copy_count_min=3,
        rotation_730d_max=1.999999,
    )

    assert [row["label"] for row in result["groups"]] == ["Low demand duplicate"]


def test_usage_facet_counts_apply_other_filters_but_exclude_own_filter(db_session):
    borrower = _borrower(db_session)
    bd = _record(db_session, "BD", authors=["A. Author", "A. Author"], collection="Saga")
    novel = _record(
        db_session, "Novel", authors=["B, Writer"], collection="Novel series", medium_type="Livre"
    )
    _copy(db_session, borrower, bd, "usage-15", "BD-A")
    _copy(db_session, borrower, bd, "usage-16", "BD-A")
    _copy(db_session, borrower, novel, "usage-17", "BD-A")
    db_session.commit()

    types = get_usage_facet_options(
        db_session,
        "medium_type",
        shelf=["BD-A"],
        medium_type=["Livre"],
    )
    authors = get_usage_facet_options(db_session, "author", shelf=["BD-A"])
    shelves = get_usage_facet_options(db_session, "shelf", medium_type=["Bande dessinée"])

    assert {option["label"]: option["copy_count"] for option in types["options"]} == {
        "Bande dessinée": 2,
        "Livre": 1,
    }
    assert (
        next(option for option in authors["options"] if option["label"] == "A. Author")[
            "copy_count"
        ]
        == 2
    )
    assert shelves["options"] == [
        {"key": "bd-a", "label": "BD-A", "copy_count": 2, "facet_value": 2.0}
    ]


def test_usage_language_and_condition_facets_exclude_their_own_filter(db_session):
    borrower = _borrower(db_session)
    french = _record(db_session, "French", authors=[], collection="Saga")
    english = _record(db_session, "English", authors=[], collection="Saga")
    unknown = _record(db_session, "Unknown language", authors=[], collection="Saga")
    english.language = "en"
    unknown.language = None
    _copy(db_session, borrower, french, "usage-fr", "BD-A")
    _copy(db_session, borrower, english, "usage-en", "BD-A", condition="damaged")
    _copy(db_session, borrower, unknown, "usage-unknown", "BD-A")
    db_session.commit()

    languages = get_usage_facet_options(db_session, "language", language="fr")
    conditions = get_usage_facet_options(db_session, "condition", condition="good")

    assert {option["label"]: option["copy_count"] for option in languages["options"]} == {
        "en": 1,
        "fr": 1,
        None: 1,
    }
    assert {option["label"]: option["copy_count"] for option in conditions["options"]} == {
        "damaged": 1,
        "good": 2,
    }


def test_usage_custom_end_date_includes_selected_day_and_excludes_next_midnight(db_session):
    borrower = _borrower(db_session)
    record = _record(db_session, "Boundary", authors=[], collection=None, medium_type="Livre")
    item = _copy(db_session, borrower, record, "usage-boundary", "Shelf")
    end_day_last_second = datetime(2025, 5, 1, 23, 59, 59)
    next_day = datetime(2025, 5, 2, 0, 0)
    for checkout in (end_day_last_second, next_day):
        db_session.add(
            CirculationTransaction(
                borrower_id=borrower.id,
                item_id=item.id,
                bibliographic_record_id=record.id,
                checkout_date=checkout,
                due_date=checkout.date() + timedelta(days=14),
                return_date=checkout + timedelta(days=7),
                status="returned",
            )
        )
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="custom",
        start_date=date(2025, 5, 1),
        end_date=date(2025, 5, 1),
    )

    assert result["summary"]["loan_count"] == 1
    assert result["groups"][0]["loan_count"] == 1


def test_custom_usage_period_has_inclusive_user_end_date(db_session):
    window = resolve_report_period(db_session, "custom", date(2025, 5, 1), date(2025, 5, 1))

    assert window.start_date == date(2025, 5, 1)
    assert window.end_date_exclusive == date(2025, 5, 2)


def test_usage_excludes_nonloanable_and_withdrawn_items(db_session):
    borrower = _borrower(db_session)
    record = _record(db_session, "Current", authors=[], collection="Series", medium_type="Livre")
    eligible = _copy(db_session, borrower, record, "usage-12", "Shelf", [date(2025, 6, 1)])
    withdrawn = _copy(db_session, borrower, record, "usage-13", "Shelf", [date(2025, 6, 1)])
    withdrawn.status = "withdrawn"
    not_loanable = _copy(db_session, borrower, record, "usage-14", "Shelf", [date(2025, 6, 1)])
    not_loanable.loanable = False
    db_session.commit()

    result = get_usage_report(db_session, group_by="shelf", report_period="all")

    assert result["summary"]["filtered_copy_count"] == 1
    assert result["summary"]["loan_count"] == 1
    assert result["groups"][0]["copy_count"] == 1
    assert result["coverage"]["shelf"]["coverage_rate"] == 1
    assert result["coverage"]["author"]["missing_copy_count"] == 1
    assert result["coverage"]["author"]["overlapping"] is True
    assert result["exclusions"] == {
        "total_excluded_copy_count": 2,
        "non_loanable_count": 1,
        "in_repair_count": 0,
        "lost_count": 0,
        "withdrawn_count": 1,
        "reason_counts_overlap": True,
    }
    assert eligible.status == "available"


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "genre"},
        {"sort_by": "sql"},
        {"direction": "sideways"},
        {"limit": 0},
        {"offset": -1},
        {"publication_year_min": 2025, "publication_year_max": 2020},
        {"acquired_from": date(2025, 2, 1), "acquired_to": date(2025, 1, 1)},
        {"shelf": [f"shelf-{value}" for value in range(31)]},
        {"report_period": "unsupported"},
    ],
)
def test_usage_service_rejects_invalid_report_parameters(db_session, params):
    with pytest.raises(ValueError):
        get_usage_report(db_session, **params)


@pytest.mark.parametrize(
    "sort_by",
    [
        "loans",
        "rotation",
        "copies",
        "titles",
        "loan_share",
        "holdings_share",
        "inactive_proportion",
        "label",
    ],
)
def test_usage_service_sorts_by_each_selectable_metric(db_session, sort_by):
    report = get_usage_report(db_session, report_period="all", sort_by=sort_by)

    assert report["groups"] == []


@pytest.mark.parametrize(
    "field,params",
    [
        ("genre", {}),
        ("shelf", {"limit": 101}),
        ("shelf", {"offset": -1}),
        ("shelf", {"publication_year_min": 2025, "publication_year_max": 2020}),
        ("shelf", {"acquired_from": date(2025, 2, 1), "acquired_to": date(2025, 1, 1)}),
        ("shelf", {"author": [f"author-{value}" for value in range(31)]}),
    ],
)
def test_usage_service_rejects_invalid_facet_parameters(db_session, field, params):
    with pytest.raises(ValueError):
        get_usage_facet_options(db_session, field, **params)


def test_author_parser_handles_legacy_and_malformed_metadata():
    assert _authors(None) == []
    assert _authors("Jane Doe") == ["Jane Doe"]
    assert _authors('"Jane Doe"') == ["Jane Doe"]
    assert _authors('{"name": "Jane Doe"}') == []
    assert _authors('["Jane Doe", " Jane  Doe ", null, ""]') == ["Jane Doe"]


def test_usage_filtering_covers_advanced_metadata_fields(db_session):
    borrower = _borrower(db_session)
    matching = _record(
        db_session, "Recent book", authors=["A. Author"], collection="Saga", medium_type="Livre"
    )
    matching.publication_year = 2020
    matching.language = "fr"
    other = _record(
        db_session, "Old book", authors=["B. Writer"], collection="Saga", medium_type="Livre"
    )
    other.publication_year = 2010
    other.language = "en"
    _copy(db_session, borrower, matching, "filter-match", "Shelf", condition="good")
    _copy(db_session, borrower, other, "filter-other", "Shelf", condition="damaged")
    db_session.commit()
    good = db_session.query(Item).filter_by(item_id="filter-match").one()
    good.acquisition_date = date(2021, 5, 1)
    old = db_session.query(Item).filter_by(item_id="filter-other").one()
    old.acquisition_date = date(2010, 5, 1)
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        publication_year_min=2015,
        publication_year_max=2025,
        acquired_from=date(2020, 1, 1),
        acquired_to=date(2022, 1, 1),
        language="FR",
        condition="good",
    )

    assert result["summary"]["filtered_copy_count"] == 1
    assert result["groups"][0]["label"] == "Recent book"


def test_usage_counts_missing_acquisition_dates_when_date_filter_excludes_them(db_session):
    record = _record(
        db_session, "Unknown acquisition", authors=[], collection=None, medium_type="Livre"
    )
    item = _copy(db_session, None, record, "filter-no-date", "Shelf")
    item.acquisition_date = None
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        acquired_from=date(2020, 1, 1),
    )

    assert result["summary"]["filtered_copy_count"] == 0
    assert result["summary"]["missing_acquisition_date_count"] == 1
    assert result["coverage"]["acquisition_date"]["coverage_rate"] is None


def test_usage_counts_missing_acquisition_dates_after_metric_filtering(db_session):
    record = _record(
        db_session, "Mixed acquisition dates", authors=[], collection=None, medium_type="Livre"
    )
    _copy(db_session, None, record, "known-acquisition", "Shelf", [])
    _copy(db_session, None, record, "unknown-acquisition", "Shelf", []).acquisition_date = None
    db_session.commit()

    result = get_usage_report(
        db_session,
        group_by="title",
        report_period="all",
        acquired_from=date(2020, 1, 1),
        copy_count_min=1,
    )

    assert result["summary"]["filtered_copy_count"] == 1
    assert result["summary"]["missing_acquisition_date_count"] == 1


def test_report_period_variants_resolve_to_canonical_date_windows(db_session):
    today = date.today()
    exact_365 = resolve_report_period(db_session, "last_365_days", observed_at=today)
    exact_730 = resolve_report_period(db_session, "last_730_days", observed_at=today)

    assert (exact_365.start_date, exact_365.end_date_exclusive) == (
        today - timedelta(days=364),
        today + timedelta(days=1),
    )
    assert (exact_730.start_date, exact_730.end_date_exclusive) == (
        today - timedelta(days=729),
        today + timedelta(days=1),
    )
    all_history = resolve_report_period(db_session, "all", observed_at=today)
    assert all_history.start_date is None
    assert all_history.end_date_exclusive is None


def test_school_year_period_reads_configured_start_month(db_session):
    start_month = max(1, date.today().month - 1)
    settings = db_session.query(SystemSettings).first()
    settings.academic_year_start_month = start_month
    db_session.commit()
    today = date.today()
    expected_year = today.year if today.month >= start_month else today.year - 1

    window = resolve_report_period(db_session, "school_year_to_date", observed_at=today)
    assert window.start_date == date(expected_year, start_month, 1)
    assert window.end_date_exclusive == today + timedelta(days=1)


def test_previous_year_window_clamps_leap_day(db_session):
    settings = db_session.query(SystemSettings).first()
    settings.academic_year_start_month = 9
    db_session.commit()

    current = resolve_report_period(
        db_session, "school_year_to_date", observed_at=date(2024, 2, 29)
    )
    window = previous_year_window(current)

    assert window.name == "previous_period"
    assert window.start_date == date(2022, 9, 1)
    assert window.end_date_exclusive == date(2023, 3, 1)
    assert window.as_dict()["end_date"] == date(2023, 2, 28).isoformat()
    assert window.direction == "same_calendar_dates_previous_year"


def test_report_period_rejects_invalid_dates_and_legacy_names(db_session):
    with pytest.raises(ValueError):
        resolve_report_period(db_session, "all", start_date=date(2025, 1, 1))
    with pytest.raises(ValueError):
        resolve_report_period(db_session, "unsupported")
    with pytest.raises(ValueError):
        resolve_report_period(db_session, "rolling_12")
    with pytest.raises(ValueError):
        resolve_report_period(db_session, "academic_year")


@pytest.mark.parametrize(
    ("name", "days"),
    [
        ("last_7_days", 7),
        ("last_30_days", 30),
        ("last_365_days", 365),
        ("last_730_days", 730),
    ],
)
def test_report_period_context_uses_exact_inclusive_calendar_days(db_session, name, days):
    observed_at = date(2024, 2, 29)
    window = resolve_report_period(db_session, name, observed_at=observed_at)

    assert window.start_date == observed_at - timedelta(days=days - 1)
    assert window.end_date_exclusive == date(2024, 3, 1)
    assert window.as_dict()["end_date"] == observed_at.isoformat()
    assert window.as_dict()["observed_at"] == observed_at.isoformat()


def test_calendar_year_to_date_includes_leap_day(db_session):
    observed_at = date(2024, 2, 29)
    window = resolve_report_period(db_session, "calendar_year_to_date", observed_at=observed_at)

    assert window.start_date == date(2024, 1, 1)
    assert window.end_date_exclusive == date(2024, 3, 1)


def test_school_year_to_date_uses_configured_month_and_today(db_session):
    settings = db_session.query(SystemSettings).first()
    settings.academic_year_start_month = 9
    db_session.commit()

    window = resolve_report_period(db_session, "school_year_to_date", observed_at=date(2024, 8, 31))

    assert window.start_date == date(2023, 9, 1)
    assert window.end_date_exclusive == date(2024, 9, 1)
    assert window.direction == "through_observation"
    next_school_year = resolve_report_period(
        db_session, "school_year_to_date", observed_at=date(2024, 9, 1)
    )
    assert next_school_year.start_date == date(2024, 9, 1)
    assert next_school_year.end_date_exclusive == date(2024, 9, 2)


def test_usage_comparison_resolves_selected_period_and_optional_reference_dates(db_session):
    settings = db_session.query(SystemSettings).first()
    settings.academic_year_start_month = 9
    borrower = _borrower(db_session)
    record = _record(db_session, "Optional comparison title", authors=[], collection="Saga")
    _copy(db_session, borrower, record, "optional-a", "Shelf", [date(2024, 1, 15)])
    _copy(db_session, borrower, record, "optional-b", "Shelf", [date(2023, 1, 15)])
    db_session.commit()

    same_period = get_usage_comparison(
        db_session,
        group_by="title",
        report_period="custom",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 31),
        comparison_mode="same_period_last_year",
    )
    assert same_period["current_period"]["start_date"] == "2024-01-01"
    assert same_period["current_period"]["end_date"] == "2024-01-31"
    assert same_period["previous_period"]["start_date"] == "2023-01-01"
    assert same_period["previous_period"]["end_date"] == "2023-01-31"
    assert same_period["current"]["loan_count"] == 1
    assert same_period["previous"]["loan_count"] == 1

    custom_period_b = get_usage_comparison(
        db_session,
        group_by="title",
        report_period="custom",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 31),
        comparison_mode="custom",
        previous_start_date=date(2023, 1, 1),
        previous_end_date=date(2023, 1, 31),
    )
    assert custom_period_b["previous_period"]["start_date"] == "2023-01-01"
    assert custom_period_b["previous_period"]["end_date"] == "2023-01-31"

    with pytest.raises(ValueError, match="complete dates"):
        get_usage_comparison(
            db_session,
            report_period="all",
            comparison_mode="same_period_last_year",
        )

    with pytest.raises(ValueError, match="requires complete dates"):
        get_usage_comparison(
            db_session,
            report_period="custom",
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            comparison_mode="custom",
        )


def test_usage_comparison_returns_period_trends_for_each_window(db_session):
    borrower = _borrower(db_session)
    record = _record(db_session, "Trend title", authors=[], collection="Trend")
    _copy(
        db_session,
        borrower,
        record,
        "trend-used-copy",
        "Trend shelf",
        [
            date(2024, 1, 2),
            date(2024, 1, 10),
            date(2024, 1, 10),
            date(2024, 1, 16),
            date(2024, 1, 16),
        ],
    )
    _copy(db_session, borrower, record, "trend-idle-copy", "Trend shelf")
    db_session.commit()

    result = get_usage_comparison(
        db_session,
        group_by="shelf",
        report_period="custom",
        start_date=date(2024, 1, 15),
        end_date=date(2024, 1, 21),
        comparison_mode="custom",
        previous_start_date=date(2024, 1, 1),
        previous_end_date=date(2024, 1, 7),
    )

    trend = result["groups"][0]["trend"]
    assert [(point["start_date"], point["end_date"]) for point in trend] == [
        ("2024-01-01", "2024-01-07"),
        ("2024-01-08", "2024-01-14"),
        ("2024-01-15", "2024-01-21"),
    ]
    assert [point["loan_count"] for point in trend] == [1, 2, 2]
    assert [point["rotation"] for point in trend] == [0.5, 1, 1]
    assert [point["loan_share"] for point in trend] == [1, 1, 1]
    assert [point["inactive_proportion"] for point in trend] == [0.5, 0.5, 0.5]
    assert trend[0]["loan_count"] == result["groups"][0]["previous"]["loan_count"]
    assert trend[-1]["loan_count"] == result["groups"][0]["current"]["loan_count"]
    assert result["groups"][0]["loan_change"] == 1


def test_usage_comparison_uses_explicit_all_history_metric_filter(db_session):
    borrower = _borrower(db_session)
    current_only = _record(db_session, "Current-only", authors=[], collection="Saga")
    previous_only = _record(db_session, "Previous-only", authors=[], collection="Saga")
    never = _record(db_session, "Never loaned", authors=[], collection="Saga")
    _copy(db_session, borrower, current_only, "compare-current-only", "BD", [date(2024, 1, 15)])
    _copy(db_session, borrower, previous_only, "compare-previous-only", "BD", [date(2023, 1, 15)])
    _copy(db_session, borrower, never, "compare-never-loaned", "BD")
    db_session.commit()
    common = {
        "group_by": "title",
        "loan_count_all_max": 0,
        "current_start_date": date(2024, 1, 1),
        "current_end_date": date(2024, 1, 31),
        "previous_start_date": date(2023, 1, 1),
        "previous_end_date": date(2023, 1, 31),
    }

    result = get_usage_comparison(db_session, **common)

    assert [
        (group["label"], group["current"]["loan_count"], group["previous"]["loan_count"])
        for group in result["groups"]
    ] == [("Never loaned", 0, 0)]
    assert "selection" not in result
    assert "selection_reference" not in result


def test_custom_report_period_requires_ordered_bounds(db_session):
    with pytest.raises(ValueError):
        resolve_report_period(
            db_session,
            "custom",
            date(2024, 2, 2),
            date(2024, 2, 1),
            observed_at=date(2024, 2, 29),
        )


def test_usage_period_context_is_returned_for_canonical_presets(db_session):
    record = _record(db_session, "Context title", authors=[], collection="Context")
    _copy(db_session, None, record, "context-copy", "Shelf")

    context_report = get_usage_report(
        db_session,
        report_period="last_7_days",
    )
    all_history_report = get_usage_report(db_session, report_period="all")

    assert context_report["period"]["name"] == "last_7_days"
    assert "observed_at" not in context_report["period"]
    assert all_history_report["period"]["name"] == "all"
    assert "observed_at" not in all_history_report["period"]


def test_report_history_includes_archives_deduplicates_ids_and_keeps_media(db_session):
    settings = db_session.query(SystemSettings).first()
    settings.academic_year_start_month = 9
    borrower = _borrower(db_session)
    record = _record(
        db_session,
        "Archived periodical",
        authors=[],
        collection="Archive",
        medium_type="Périodique",
    )
    item = _copy(db_session, borrower, record, "archive-copy", "Shelf", [date(2024, 1, 1)])
    db_session.flush()
    current = db_session.query(CirculationTransaction).filter_by(item_id=item.id).one()
    db_session.execute(
        text(
            "CREATE TABLE circulation_transaction_archive "
            "(id INTEGER, item_id INTEGER, checkout_date DATETIME, return_date DATETIME)"
        )
    )
    db_session.execute(
        text(
            "INSERT INTO circulation_transaction_archive "
            "(id, item_id, checkout_date, return_date) "
            "VALUES (:id, :item_id, :checkout_date, :return_date)"
        ),
        {
            "id": current.id,
            "item_id": item.id,
            "checkout_date": current.checkout_date,
            "return_date": current.return_date,
        },
    )
    db_session.execute(
        text(
            "INSERT INTO circulation_transaction_archive "
            "(id, item_id, checkout_date, return_date) "
            "VALUES (:id, :item_id, :checkout_date, :return_date)"
        ),
        {
            "id": current.id + 1000,
            "item_id": item.id,
            "checkout_date": datetime(2023, 1, 1),
            "return_date": datetime(2023, 1, 8),
        },
    )

    history = circulation_history_subquery(db_session)
    history_rows = db_session.query(history.c.id).order_by(history.c.id).all()
    counts = loan_counts_by_item(db_session)
    loan_count = db_session.query(counts.c.loan_count).filter(counts.c.item_id == item.id).scalar()
    report = get_usage_report(db_session, group_by="medium_type", report_period="all")
    comparison = get_usage_comparison(
        db_session,
        group_by="medium_type",
        report_period="custom",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 1),
        comparison_mode="custom",
        previous_start_date=date(2023, 1, 1),
        previous_end_date=date(2023, 1, 31),
    )

    assert [row[0] for row in history_rows] == [current.id, current.id + 1000]
    assert has_archived_transactions(db_session)
    assert loan_count == 2
    assert report["groups"][0]["label"] == "Périodique"
    assert report["groups"][0]["loan_count"] == 2
    assert comparison["current"]["loan_count"] == 1
    assert comparison["previous"]["loan_count"] == 1


def test_usage_counts_checkout_once_even_when_transaction_has_renewals(db_session):
    borrower = _borrower(db_session)
    record = _record(db_session, "Renewed book", authors=[], collection=None, medium_type="Livre")
    item = _copy(db_session, borrower, record, "renewed-copy", "Shelf")
    db_session.add(
        CirculationTransaction(
            borrower_id=borrower.id,
            item_id=item.id,
            bibliographic_record_id=record.id,
            checkout_date=datetime(2025, 1, 1),
            due_date=date(2025, 1, 15),
            return_date=datetime(2025, 2, 12),
            status="returned",
            renewal_count=4,
        )
    )
    db_session.commit()

    result = get_usage_report(db_session, group_by="title", report_period="all")

    assert result["summary"]["loan_count"] == 1
    assert result["groups"][0]["loan_count"] == 1


def test_usage_exclusion_reasons_include_repair_and_lost_items(db_session):
    record = _record(db_session, "Excluded", authors=[], collection=None, medium_type="Livre")
    repair = _copy(db_session, None, record, "repair-copy", "Shelf")
    repair.status = "in_repair"
    lost = _copy(db_session, None, record, "lost-copy", "Shelf")
    lost.status = "lost"
    db_session.commit()

    result = get_usage_report(db_session, group_by="title", report_period="all")

    assert result["summary"]["filtered_copy_count"] == 0
    assert result["exclusions"]["in_repair_count"] == 1
    assert result["exclusions"]["lost_count"] == 1
