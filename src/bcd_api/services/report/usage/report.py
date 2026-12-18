"""Grouped Usage report queries and report-specific aggregation."""

from __future__ import annotations

from datetime import date, datetime
from math import isfinite
from typing import Any

from sqlalchemy.orm import Session

from ..periods import resolve_report_period
from ._common import (
    EXCLUDED_FILTER_FIELDS,
    GROUP_FIELDS,
    MAX_FILTER_VALUES,
    SNAPSHOT_PERIOD_COLUMNS,
    _append_crew_score_criteria,
    _authors,
    _date_bound,
    _search_tokens,
    _selected_values,
    _snapshot_filter_clause,
    _validate_search_field_conditions,
    _validate_search_fields_all,
    _validate_search_fields_any,
    _validate_search_fields_equal,
    _validate_search_fields_exact,
    _validate_search_fields_exact_none,
    _validate_search_fields_none,
    normalize_label,
)

ROTATION_HISTOGRAM_MAX_BIN = 20

METRIC_RANGE_FIELDS = (
    "copy_count",
    "loan_count",
    "loan_count_730d",
    "loan_count_all",
    "rotation_730d",
    "loan_share",
    "holdings_share",
    "inactive_proportion",
)

METRIC_HISTOGRAM_FIELDS = ("copy_count", "loan_count", "rotation", *METRIC_RANGE_FIELDS[2:])

COVERAGE_FIELDS = (
    "shelf",
    "medium_type",
    "target_audience",
    "level",
    "author",
    "collection",
    "acquisition_date",
)


def _metric_histograms(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build bounded numeric distributions for the report's quantitative indicators."""
    histograms: dict[str, dict[str, Any]] = {}
    for field in METRIC_HISTOGRAM_FIELDS:
        values = [float(row[field]) for row in rows if row.get(field) is not None]
        missing_count = len(rows) - len(values)
        if not values:
            histograms[field] = {
                "min_value": None,
                "max_value": None,
                "value_count": 0,
                "missing_count": missing_count,
                "bins": [],
            }
            continue
        minimum, maximum = min(values), max(values)
        bin_count = min(20, max(1, int(len(values) ** 0.5)))
        width = (maximum - minimum) / bin_count if maximum > minimum else 0
        counts: dict[int, int] = {}
        for value in values:
            index = min(int((value - minimum) / width), bin_count - 1) if width else 0
            counts[index] = counts.get(index, 0) + 1
        bins = []
        for index in range(bin_count):
            start = minimum + width * index if width else minimum
            end = maximum if index == bin_count - 1 or not width else minimum + width * (index + 1)
            bins.append({"start": start, "end": end, "count": counts.get(index, 0)})
        histograms[field] = {
            "min_value": minimum,
            "max_value": maximum,
            "value_count": len(values),
            "missing_count": missing_count,
            "bins": bins,
        }
    return histograms


def _rotation_histogram(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Count title groups into safe integer rotation bins; the last bin is open-ended."""
    counts: dict[int, int] = {}
    for row in rows:
        rotation = row.get("rotation")
        if rotation is None:
            continue
        bin_number = min(int(rotation), ROTATION_HISTOGRAM_MAX_BIN)
        counts[bin_number] = counts.get(bin_number, 0) + 1
    return [
        {
            "bin": bin_number,
            "title_count": count,
            "overflow": bin_number == ROTATION_HISTOGRAM_MAX_BIN,
        }
        for bin_number, count in sorted(counts.items())
    ]


def _filter_title_rotation_rows(
    rows: list[dict[str, Any]],
    *,
    rotation_min: float | None,
    rotation_max: float | None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if rotation_min is None and rotation_max is None:
        return rows, None
    filtered = [
        row
        for row in rows
        if row["rotation"] is not None
        and (rotation_min is None or row["rotation"] >= rotation_min)
        and (rotation_max is None or row["rotation"] <= rotation_max)
    ]
    copy_count = sum(row["copy_count"] for row in filtered)
    title_count = sum(row["title_count"] for row in filtered)
    loan_count = sum(row["loan_count"] for row in filtered)
    used_copy_count = sum(row["used_copy_count"] for row in filtered)
    used_title_count = sum(row["used_title_count"] for row in filtered)
    missing = {
        field: sum(row.get("_coverage_missing", {}).get(field, 0) for row in filtered)
        for field in COVERAGE_FIELDS
    }
    for row in filtered:
        row["loan_share"] = row["loan_count"] / loan_count if loan_count else None
        row["holdings_share"] = row["copy_count"] / copy_count if copy_count else None
    return filtered, {
        "filtered_copy_count": copy_count,
        "filtered_title_count": title_count,
        "used_copy_count": used_copy_count,
        "used_title_count": used_title_count,
        "loan_count": loan_count,
        "coverage_missing": missing,
    }


def _filter_metric_rows(
    rows: list[dict[str, Any]],
    metric_ranges: dict[str, tuple[float | None, float | None]],
    metric_not_equal: dict[str, list[float]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    active_ranges = {
        field: bounds
        for field, bounds in metric_ranges.items()
        if any(v is not None for v in bounds)
    }
    active_exclusions = {
        field: values for field, values in (metric_not_equal or {}).items() if values
    }
    if not active_ranges and not active_exclusions:
        return rows, None
    filtered = [
        row
        for row in rows
        if all(
            row.get(field) is not None
            and (minimum is None or row[field] >= minimum)
            and (maximum is None or row[field] <= maximum)
            for field, (minimum, maximum) in active_ranges.items()
        )
        and all(
            row.get(field) is None or all(row[field] != excluded for excluded in values)
            for field, values in active_exclusions.items()
        )
    ]
    copy_count = sum(row["copy_count"] for row in filtered)
    title_count = sum(row["title_count"] for row in filtered)
    loan_count = sum(row["loan_count"] for row in filtered)
    for row in filtered:
        row["loan_share"] = row["loan_count"] / loan_count if loan_count else None
        row["holdings_share"] = row["copy_count"] / copy_count if copy_count else None
    missing = {
        field: sum(row.get("_coverage_missing", {}).get(field, 0) for row in filtered)
        for field in COVERAGE_FIELDS
    }
    return filtered, {
        "filtered_copy_count": copy_count,
        "filtered_title_count": title_count,
        "used_copy_count": sum(row["used_copy_count"] for row in filtered),
        "used_title_count": sum(row["used_title_count"] for row in filtered),
        "loan_count": loan_count,
        "coverage_missing": missing,
    }


def _get_snapshot_usage_report(
    db: Session,
    *,
    analytics_connection: Any,
    group_by: str,
    snapshot_period: str,
    start_date: date | None,
    end_date: date | None,
    filter_values: dict[str, set[str]],
    exclude_filter_values: dict[str, set[str]],
    publication_year_min: int | None,
    publication_year_max: int | None,
    acquired_from: date | None,
    acquired_to: date | None,
    include_missing_publication_year: bool,
    include_missing_acquisition_date: bool,
    only_missing_last_inventoried_at: bool,
    language: str | None,
    condition: str | None,
    crew_score_min: int | None,
    crew_score_max: int | None,
    report_search: str | None,
    report_search_any: list[str] | None,
    report_search_any_groups: list[dict[str, Any]] | None,
    report_search_fields_any: dict[str, list[str]] | None,
    report_search_fields_any_groups: list[dict[str, list[str]]] | None,
    report_search_fields_all: dict[str, list[str]] | None,
    report_search_field_conditions: list[dict[str, Any]] | None,
    report_search_fields_equal: dict[str, list[str]] | None,
    report_search_fields_exact: dict[str, list[str]] | None,
    report_search_fields_none: dict[str, list[str]] | None,
    report_search_fields_exact_none: dict[str, list[str]] | None,
    title_search: str | None,
    barcode_constraints: list[list[str]] | None,
    barcode_exclusions: list[list[str]] | None,
    scope_barcodes: list[str] | None,
    publication_year_not_equal: list[float] | None,
    acquired_not_equal: list[date] | None,
    crew_score_not_equal: list[float] | None,
    reader_age_not_equal: list[int] | None,
    only_present_publication_year: bool,
    only_present_acquisition_date: bool,
    only_present_last_inventoried_at: bool,
    rotation_min: float | None,
    rotation_max: float | None,
    metric_ranges: dict[str, tuple[float | None, float | None]],
    metric_not_equal: dict[str, list[float]],
    sort_by: str,
    direction: str,
    limit: int | None,
    offset: int,
    include_total: bool,
    snapshot_status: dict[str, Any],
    reader_age: list[int] | None = None,
    period_label: str | None = None,
) -> dict[str, Any]:
    """Aggregate usage periods in SQLite over persisted copy and loan-date facts."""
    from ..usage_snapshot import _read_inventory_metadata

    connection = analytics_connection
    facts_table = "main.bcd_usage_facts"
    if snapshot_period in SNAPSHOT_PERIOD_COLUMNS:
        loan_column, last_column = SNAPSHOT_PERIOD_COLUMNS[snapshot_period]
    else:
        if start_date is None or end_date is None:
            raise ValueError("A published custom period requires complete date bounds")
        connection.exec_driver_sql("DROP TABLE IF EXISTS temp.bcd_usage_custom_facts")
        connection.exec_driver_sql(
            "CREATE TEMP TABLE bcd_usage_custom_facts AS "
            "SELECT f.*, COALESCE(d.loans_custom, 0) AS loans_custom, "
            "d.last_custom FROM main.bcd_usage_facts AS f "
            "LEFT JOIN (SELECT item_pk, COUNT(*) AS loans_custom, "
            "MAX(checkout_date) AS last_custom FROM main.bcd_usage_loan_dates "
            "WHERE checkout_date>=? AND checkout_date<? GROUP BY item_pk) AS d "
            "ON d.item_pk=f.item_pk",
            (_date_bound(start_date), _date_bound(end_date)),
        )
        facts_table = "temp.bcd_usage_custom_facts"
        loan_column, last_column = ("loans_custom", "last_custom")
    if reader_age:
        age_conditions = ["reader_age IN (" + ",".join("?" for _ in reader_age) + ")"]
        age_params: list[Any] = list(reader_age)
        if start_date is not None:
            age_conditions.append("checkout_date>=?")
            age_params.append(_date_bound(start_date))
        if end_date is not None:
            age_conditions.append("checkout_date<?")
            age_params.append(_date_bound(end_date))
        connection.exec_driver_sql("DROP TABLE IF EXISTS temp.bcd_usage_reader_age_loans")
        connection.exec_driver_sql(
            "CREATE TEMP TABLE bcd_usage_reader_age_loans AS "
            "SELECT item_pk, COUNT(*) AS loans_reader_age, MAX(checkout_date) AS last_reader_age "
            "FROM main.bcd_usage_age_loan_dates WHERE "
            + " AND ".join(age_conditions)
            + " GROUP BY item_pk",
            tuple(age_params),
        )
        connection.exec_driver_sql("DROP TABLE IF EXISTS temp.bcd_usage_reader_age_facts")
        connection.exec_driver_sql(
            "CREATE TEMP TABLE bcd_usage_reader_age_facts AS "
            f"SELECT f.*, COALESCE(a.loans_reader_age,0) AS loans_reader_age, "
            f"a.last_reader_age FROM {facts_table} AS f "
            "LEFT JOIN temp.bcd_usage_reader_age_loans AS a ON a.item_pk=f.item_pk"
        )
        facts_table = "temp.bcd_usage_reader_age_facts"
        loan_column, last_column = ("loans_reader_age", "last_reader_age")
    where_sql, where_params = _snapshot_filter_clause(
        filter_values,
        exclude_filters=exclude_filter_values,
        publication_year_min=publication_year_min,
        publication_year_max=publication_year_max,
        acquired_from=acquired_from,
        acquired_to=acquired_to,
        include_missing_publication_year=include_missing_publication_year,
        include_missing_acquisition_date=include_missing_acquisition_date,
        only_missing_last_inventoried_at=only_missing_last_inventoried_at,
        only_present_publication_year=only_present_publication_year,
        only_present_acquisition_date=only_present_acquisition_date,
        only_present_last_inventoried_at=only_present_last_inventoried_at,
        language=language,
        condition=condition,
        report_search=report_search,
        report_search_any=report_search_any,
        report_search_any_groups=report_search_any_groups,
        report_search_fields_any=report_search_fields_any,
        report_search_fields_any_groups=report_search_fields_any_groups,
        report_search_fields_all=report_search_fields_all,
        report_search_field_conditions=report_search_field_conditions,
        report_search_fields_equal=report_search_fields_equal,
        report_search_fields_exact=report_search_fields_exact,
        report_search_fields_none=report_search_fields_none,
        report_search_fields_exact_none=report_search_fields_exact_none,
        title_search=title_search,
        barcode_constraints=barcode_constraints,
        barcode_exclusions=barcode_exclusions,
        scope_barcodes=scope_barcodes,
        publication_year_not_equal=publication_year_not_equal,
        acquired_not_equal=acquired_not_equal,
        crew_score_not_equal=crew_score_not_equal,
        reader_age_not_equal=reader_age_not_equal,
        report_start_date=start_date,
        report_end_date=end_date,
    )
    where_params = list(where_params)
    where_sql, where_params = _append_crew_score_criteria(
        where_sql,
        where_params,
        crew_score_min=crew_score_min,
        crew_score_max=crew_score_max,
    )
    summary = connection.exec_driver_sql(
        f"SELECT COUNT(*), COUNT(DISTINCT f.title_id), "
        f"COALESCE(SUM(f.{loan_column}),0), "
        f"COUNT(DISTINCT CASE WHEN f.{loan_column}>0 THEN f.item_pk END), "
        f"COUNT(DISTINCT CASE WHEN f.{loan_column}>0 THEN f.title_id END), "
        "SUM(CASE WHEN f.shelf_key='__missing__' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN f.medium_type_key='__missing__' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN f.target_audience_key='__missing__' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN json_array_length(f.author_pairs_json)=0 THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN f.collection_key='__missing__' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN f.level_key='__missing__' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN NULLIF(f.acquisition_date, '') IS NULL THEN 1 ELSE 0 END) "
        f"FROM {facts_table} AS f WHERE {where_sql}",
        tuple(where_params),
    ).one()
    scope_copies, scope_titles, scope_loans, scope_used_copies, scope_used_titles = (
        int(summary[i] or 0) for i in range(5)
    )
    missing_counts = {
        "shelf": int(summary[5] or 0),
        "medium_type": int(summary[6] or 0),
        "target_audience": int(summary[7] or 0),
        "author": int(summary[8] or 0),
        "collection": int(summary[9] or 0),
        "level": int(summary[10] or 0),
        "acquisition_date": int(summary[11] or 0),
    }
    missing_acquisition = 0
    missing_acquisition_by_group: dict[str, int] = {}
    if (
        acquired_from is not None or acquired_to is not None
    ) and not include_missing_acquisition_date:
        no_acquisition_sql, no_acquisition_params = _snapshot_filter_clause(
            filter_values,
            exclude_filters=exclude_filter_values,
            publication_year_min=publication_year_min,
            publication_year_max=publication_year_max,
            acquired_from=None,
            acquired_to=None,
            include_missing_publication_year=include_missing_publication_year,
            include_missing_acquisition_date=False,
            only_missing_last_inventoried_at=only_missing_last_inventoried_at,
            language=language,
            condition=condition,
            report_search=report_search,
            report_search_any=report_search_any,
            report_search_any_groups=report_search_any_groups,
            report_search_fields_any=report_search_fields_any,
            report_search_fields_any_groups=report_search_fields_any_groups,
            report_search_fields_all=report_search_fields_all,
            report_search_field_conditions=report_search_field_conditions,
            report_search_fields_equal=report_search_fields_equal,
            report_search_fields_exact=report_search_fields_exact,
            report_search_fields_none=report_search_fields_none,
            report_search_fields_exact_none=report_search_fields_exact_none,
            title_search=title_search,
            barcode_constraints=barcode_constraints,
            barcode_exclusions=barcode_exclusions,
            scope_barcodes=scope_barcodes,
            publication_year_not_equal=publication_year_not_equal,
            crew_score_not_equal=crew_score_not_equal,
            reader_age_not_equal=reader_age_not_equal,
            report_start_date=start_date,
            report_end_date=end_date,
            only_present_publication_year=only_present_publication_year,
            only_present_last_inventoried_at=only_present_last_inventoried_at,
            include_acquisition=False,
        )
        no_acquisition_sql, no_acquisition_params = _append_crew_score_criteria(
            no_acquisition_sql,
            list(no_acquisition_params),
            crew_score_min=crew_score_min,
            crew_score_max=crew_score_max,
        )
        if rotation_min is not None or rotation_max is not None:
            rotation_predicates = []
            rotation_parameters: list[Any] = []
            if rotation_min is not None:
                rotation_predicates.append("SUM(r." + loan_column + ") * 1.0 / COUNT(*) >= ?")
                rotation_parameters.append(rotation_min)
            if rotation_max is not None:
                rotation_predicates.append("SUM(r." + loan_column + ") * 1.0 / COUNT(*) <= ?")
                rotation_parameters.append(rotation_max)
            rotation_scope_where, rotation_scope_params = _snapshot_filter_clause(
                filter_values,
                exclude_filters=exclude_filter_values,
                publication_year_min=publication_year_min,
                publication_year_max=publication_year_max,
                acquired_from=None,
                acquired_to=None,
                include_missing_publication_year=include_missing_publication_year,
                include_missing_acquisition_date=False,
                only_missing_last_inventoried_at=only_missing_last_inventoried_at,
                language=language,
                condition=condition,
                report_search=report_search,
                report_search_any=report_search_any,
                report_search_any_groups=report_search_any_groups,
                report_search_fields_any=report_search_fields_any,
                report_search_fields_any_groups=report_search_fields_any_groups,
                report_search_fields_all=report_search_fields_all,
                report_search_field_conditions=report_search_field_conditions,
                report_search_fields_equal=report_search_fields_equal,
                report_search_fields_exact=report_search_fields_exact,
                report_search_fields_none=report_search_fields_none,
                report_search_fields_exact_none=report_search_fields_exact_none,
                title_search=title_search,
                barcode_constraints=barcode_constraints,
                barcode_exclusions=barcode_exclusions,
                scope_barcodes=scope_barcodes,
                publication_year_not_equal=publication_year_not_equal,
                crew_score_not_equal=crew_score_not_equal,
                reader_age_not_equal=reader_age_not_equal,
                report_start_date=start_date,
                report_end_date=end_date,
                only_present_publication_year=only_present_publication_year,
                only_present_last_inventoried_at=only_present_last_inventoried_at,
                include_acquisition=False,
                alias="r",
            )
            rotation_scope_where, rotation_scope_params = _append_crew_score_criteria(
                rotation_scope_where,
                list(rotation_scope_params),
                crew_score_min=crew_score_min,
                crew_score_max=crew_score_max,
                alias="r",
            )
            no_acquisition_sql += (
                f" AND f.title_id IN (SELECT r.title_id FROM {facts_table} AS r "
                f"WHERE {rotation_scope_where} GROUP BY r.title_id "
                f"HAVING {' AND '.join(rotation_predicates)})"
            )
            no_acquisition_params.extend([*rotation_scope_params, *rotation_parameters])

        metric_filter_active = any(
            bound is not None for bounds in metric_ranges.values() for bound in bounds
        ) or any(metric_not_equal.values())
        if rotation_min is not None or rotation_max is not None or metric_filter_active:
            group_key_expression = {
                "item": "CAST(f.item_pk AS TEXT)",
                "title": "CAST(f.title_id AS TEXT)",
                "shelf": "f.shelf_key",
                "medium_type": "f.medium_type_key",
                "level": "f.level_key",
                "target_audience": "f.target_audience_key",
                "collection": "f.collection_key",
            }.get(group_by)
            if group_key_expression is None:
                raise ValueError(
                    "Missing-acquisition metric filters are unsupported for this grouping"
                )
            missing_rows = connection.exec_driver_sql(
                f"SELECT {group_key_expression}, COUNT(*) FROM {facts_table} AS f "
                f"WHERE {no_acquisition_sql} AND NULLIF(f.acquisition_date, '') IS NULL "
                f"GROUP BY {group_key_expression}",
                tuple(no_acquisition_params),
            ).all()
            missing_acquisition_by_group = {
                str(group_key): int(count) for group_key, count in missing_rows
            }
            missing_acquisition = sum(missing_acquisition_by_group.values())
        else:
            missing_acquisition = int(
                connection.exec_driver_sql(
                    f"SELECT COUNT(*) FROM {facts_table} AS f "
                    f"WHERE {no_acquisition_sql} AND NULLIF(f.acquisition_date, '') IS NULL",
                    tuple(no_acquisition_params),
                ).scalar_one()
            )

    coverage_expressions = {
        "shelf": "f.shelf_key='__missing__'",
        "medium_type": "f.medium_type_key='__missing__'",
        "target_audience": "f.target_audience_key='__missing__'",
        "level": "f.level_key='__missing__'",
        "author": "json_array_length(f.author_pairs_json)=0",
        "collection": "f.collection_key='__missing__'",
        "acquisition_date": "NULLIF(f.acquisition_date, '') IS NULL",
    }
    filtered_columns = [
        "f.item_pk",
        "f.barcode",
        "f.title_id",
        f"f.{loan_column} AS period_loans",
        f"f.{last_column} AS last_checkout",
        "f.loans_730d AS loans_730d",
        "f.loans_all AS loans_all",
    ]
    if group_by in {"item", "title"}:
        filtered_columns.extend(
            [
                "f.title AS item_title",
                "f.authors_json AS record_authors",
                "f.medium_type AS record_medium_type",
                "f.collection AS record_collection",
                "f.series_number AS record_series_number",
            ]
        )
        if group_by == "item":
            filtered_columns.extend(
                [
                    "f.condition AS item_condition",
                    "f.shelf AS item_shelf",
                    "f.acquisition_date AS item_acquisition_date",
                    "f.last_inventoried_at AS item_last_inventoried_at",
                    "f.publication_year AS item_publication_year",
                    "f.crew_score AS item_crew_score",
                ]
            )
            group_columns = (
                "f.item_pk, f.title_id, f.barcode, f.period_loans, f.last_checkout, "
                "f.item_title, f.record_authors, f.record_medium_type, f.record_collection, "
                "f.record_series_number, f.item_condition, f.item_shelf, "
                "f.item_acquisition_date, f.item_last_inventoried_at, "
                "f.item_publication_year, f.item_crew_score, "
                "CAST(f.item_pk AS TEXT) AS group_key, "
                "f.barcode AS group_label"
            )
        else:
            filtered_columns.extend(
                f"CASE WHEN {expression} THEN 1 ELSE 0 END AS missing_{field}"
                for field, expression in coverage_expressions.items()
            )
            group_columns = (
                "f.item_pk, f.title_id, f.barcode, f.period_loans, f.last_checkout, "
                "f.item_title, f.record_authors, f.record_medium_type, f.record_collection, "
                "f.record_series_number, CAST(f.title_id AS TEXT) AS group_key, "
                "COALESCE(f.item_title, '') AS group_label, "
                + ", ".join(f"f.missing_{field}" for field in coverage_expressions)
            )
        group_join = ""
    elif group_by == "author":
        filtered_columns.append("f.author_pairs_json")
        group_columns = (
            "f.item_pk, f.title_id, f.barcode, f.period_loans, f.last_checkout, "
            "json_extract(a.value, '$.key') AS group_key, "
            "json_extract(a.value, '$.label') AS group_label"
        )
        group_join = "JOIN json_each(f.author_pairs_json) AS a"
    else:
        field_columns = {
            "shelf": ("shelf_key", "shelf"),
            "medium_type": ("medium_type_key", "medium_type"),
            "target_audience": ("target_audience_key", "target_audience"),
            "level": ("level_key", "level"),
            "collection": ("collection_key", "collection"),
        }
        key_column, label_column = field_columns[group_by]
        filtered_columns.extend([f"f.{key_column}", f"f.{label_column}"])
        group_columns = (
            "f.item_pk, f.title_id, f.barcode, f.period_loans, f.last_checkout, "
            f"f.{key_column} AS group_key, COALESCE(f.{label_column}, '') AS group_label"
        )
        group_join = ""

    if group_by != "title":
        filtered_columns.extend(
            f"CASE WHEN {expression} THEN 1 ELSE 0 END AS missing_{field}"
            for field, expression in coverage_expressions.items()
        )
        group_columns += ", " + ", ".join(f"f.missing_{field}" for field in coverage_expressions)
    group_columns += ", f.loans_730d, f.loans_all"
    group_rows = (
        f"WITH filtered AS MATERIALIZED (SELECT {', '.join(filtered_columns)} "
        f"FROM {facts_table} AS f WHERE {where_sql}), "
        f"group_rows AS MATERIALIZED (SELECT {group_columns} FROM filtered AS f {group_join}"
    )
    if group_by == "author":
        group_rows += (
            " UNION ALL SELECT f.item_pk, f.title_id, f.barcode, f.period_loans, "
            "f.last_checkout, '__missing__' AS group_key, NULL AS group_label, "
            + ", ".join(f"f.missing_{field}" for field in coverage_expressions)
            + ", f.loans_730d, f.loans_all"
            + " FROM filtered AS f WHERE json_array_length(f.author_pairs_json)=0"
        )
    group_rows += ") "
    coverage_aggregate_sql = ", " + ", ".join(
        f"SUM(missing_{field}) AS missing_{field}" for field in coverage_expressions
    )
    coverage_select_sql = ", " + ", ".join(
        f"aggregates.missing_{field}" for field in coverage_expressions
    )
    grouped = connection.exec_driver_sql(
        group_rows + ", aggregates AS (SELECT group_key, COUNT(DISTINCT item_pk) AS copy_count, "
        "COUNT(DISTINCT title_id) AS title_count, "
        "COUNT(DISTINCT CASE WHEN period_loans>0 THEN item_pk END) AS used_copy_count, "
        "COUNT(DISTINCT CASE WHEN period_loans>0 THEN title_id END) AS used_title_count, "
        "COALESCE(SUM(period_loans),0) AS loan_count, "
        "SUM(CASE WHEN period_loans=0 THEN 1 ELSE 0 END) AS inactive_count, "
        "MAX(last_checkout) AS last_checkout"
        + coverage_aggregate_sql
        + ", SUM(loans_730d) AS loans_730d, SUM(loans_all) AS loans_all"
        + " FROM group_rows GROUP BY group_key), "
        "representatives AS (SELECT r.group_key, r.group_label"
        + (
            ", r.item_title, r.title_id, r.record_authors, r.record_medium_type, "
            "r.record_collection, r.record_series_number"
            if group_by in {"item", "title"}
            else ""
        )
        + (
            ", r.item_condition, r.item_shelf, r.item_acquisition_date, "
            "r.item_last_inventoried_at, r.item_publication_year, r.item_crew_score"
            if group_by == "item"
            else ""
        )
        + " FROM group_rows AS r JOIN "
        "(SELECT group_key, MIN(barcode) AS first_barcode FROM group_rows GROUP BY group_key) "
        "first_row ON first_row.group_key=r.group_key AND first_row.first_barcode=r.barcode) "
        "SELECT aggregates.group_key, representatives.group_label, aggregates.copy_count, "
        "aggregates.title_count, aggregates.used_copy_count, aggregates.used_title_count, "
        "aggregates.loan_count, aggregates.inactive_count, aggregates.last_checkout"
        + coverage_select_sql
        + (
            ", representatives.item_title, representatives.title_id, representatives.record_authors, "
            "representatives.record_medium_type, representatives.record_collection, "
            "representatives.record_series_number"
            if group_by in {"item", "title"}
            else ""
        )
        + (
            ", representatives.item_condition, representatives.item_shelf, "
            "representatives.item_acquisition_date, representatives.item_last_inventoried_at, "
            "representatives.item_publication_year, representatives.item_crew_score"
            if group_by == "item"
            else ""
        )
        + ", aggregates.loans_730d, aggregates.loans_all"
        + " FROM aggregates JOIN representatives "
        "ON representatives.group_key=aggregates.group_key",
        tuple(where_params),
    ).all()

    inventory = _read_inventory_metadata(connection)
    rows = []
    for grouped_row in grouped:
        (
            key,
            label,
            copies,
            titles,
            used_copies,
            used_titles,
            loans,
            inactive,
            last_checkout,
        ) = grouped_row[:9]
        coverage_count = len(coverage_expressions)
        row_coverage_missing = dict(
            zip(coverage_expressions, map(int, grouped_row[9 : 9 + coverage_count]))
        )
        record_metadata = (
            grouped_row[9 + coverage_count : 15 + coverage_count]
            if group_by in {"item", "title"}
            else (None, None, None, None, None, None)
        )
        item_metadata = (
            grouped_row[15 + coverage_count : 21 + coverage_count]
            if group_by == "item"
            else (None, None, None, None, None, None)
        )
        copies, titles, used_copies, used_titles, loans, inactive = map(
            int, (copies, titles, used_copies, used_titles, loans, inactive)
        )
        rows.append(
            {
                "key": str(key),
                "label": label or None,
                "title_count": titles,
                "copy_count": copies,
                "used_title_count": used_titles,
                "used_copy_count": used_copies,
                "loan_count": loans,
                "rotation": loans / copies if copies else None,
                "inactive_copy_count": inactive,
                "inactive_proportion": inactive / copies if copies else None,
                "last_checkout": (
                    datetime.fromisoformat(last_checkout).isoformat() if last_checkout else None
                ),
                "item_id": label if group_by == "item" else None,
                "title": record_metadata[0],
                "title_id": record_metadata[1],
                "authors": _authors(record_metadata[2]),
                "medium_type": record_metadata[3],
                "collection": record_metadata[4],
                "series_number": record_metadata[5],
                "condition": item_metadata[0],
                "shelf_location": item_metadata[1],
                "acquisition_date": item_metadata[2],
                "last_inventoried_at": item_metadata[3],
                "publication_year": item_metadata[4],
                "crew_score": (
                    int(item_metadata[5])
                    if group_by == "item" and item_metadata[5] is not None
                    else None
                ),
                "loan_count_730d": int(grouped_row[-2] or 0),
                "loan_count_all": int(grouped_row[-1] or 0),
                "rotation_730d": int(grouped_row[-2] or 0) / copies if copies else None,
                "loan_share": (
                    None if group_by == "author" or not scope_loans else loans / scope_loans
                ),
                "holdings_share": (
                    None if group_by == "author" or not scope_copies else copies / scope_copies
                ),
                "_coverage_missing": row_coverage_missing,
            }
        )
    rotation_histogram = _rotation_histogram(rows) if group_by == "title" else []
    metric_histograms = _metric_histograms(rows)
    rows, rotation_scope = _filter_title_rotation_rows(
        rows, rotation_min=rotation_min, rotation_max=rotation_max
    )
    rows, metric_scope = _filter_metric_rows(rows, metric_ranges, metric_not_equal)
    if metric_scope is not None:
        rotation_scope = metric_scope
    if rotation_scope is not None:
        scope_copies = rotation_scope["filtered_copy_count"]
        scope_titles = rotation_scope["filtered_title_count"]
        scope_loans = rotation_scope["loan_count"]
        scope_used_copies = rotation_scope["used_copy_count"]
        scope_used_titles = rotation_scope["used_title_count"]
        missing_counts = rotation_scope["coverage_missing"]
        if metric_scope is not None or rotation_min is not None or rotation_max is not None:
            missing_acquisition = sum(
                missing_acquisition_by_group.get(str(row["key"]), 0) for row in rows
            )
    sort_key = {
        "loans": "loan_count",
        "rotation": "rotation",
        "copies": "copy_count",
        "titles": "title_count",
        "loan_share": "loan_share",
        "holdings_share": "holdings_share",
        "inactive_proportion": "inactive_proportion",
        "crew_score": "crew_score",
        "label": "label",
    }[sort_by]
    reverse = direction == "desc"
    rows.sort(
        key=lambda row: (
            row[sort_key] is None,
            row[sort_key] if row[sort_key] is not None else "",
            normalize_label(row["label"]),
            str(row["key"]),
        ),
        reverse=reverse,
    )
    paged = rows[offset:] if limit is None else rows[offset : offset + limit]
    for index, row in enumerate(paged, start=offset + 1):
        row["rank"] = index
        row.pop("_coverage_missing", None)

    coverage = {
        field: {
            "eligible_copy_count": scope_copies,
            "classified_copy_count": scope_copies - missing_count,
            "missing_copy_count": missing_count,
            "coverage_rate": (
                (scope_copies - missing_count) / scope_copies if scope_copies else None
            ),
            "overlapping": field == "author",
        }
        for field, missing_count in missing_counts.items()
    }
    return {
        "groups": paged,
        "rotation_histogram": rotation_histogram,
        "metric_histograms": metric_histograms,
        "coverage": coverage,
        "exclusions": {
            "total_excluded_copy_count": inventory["excluded_copy_count"],
            "non_loanable_count": inventory["non_loanable_count"],
            "in_repair_count": inventory["in_repair_count"],
            "lost_count": inventory["lost_count"],
            "withdrawn_count": inventory["withdrawn_count"],
            "reason_counts_overlap": True,
        },
        "summary": {
            "filtered_copy_count": scope_copies,
            "filtered_title_count": scope_titles,
            "used_copy_count": scope_used_copies,
            "used_title_count": scope_used_titles,
            "loan_count": scope_loans,
            "eligible_whole_collection_copy_count": inventory["eligible_copy_count"],
            "filtered_collection_share": (
                scope_copies / inventory["eligible_copy_count"]
                if inventory["eligible_copy_count"]
                else None
            ),
            "missing_acquisition_date_count": missing_acquisition,
        },
        "period": {
            "name": period_label or snapshot_period,
            "start_date": start_date.isoformat() if start_date else None,
            "end_date_exclusive": end_date.isoformat() if end_date else None,
        },
        "group_by": group_by,
        "attribution": {
            "overlapping": group_by == "author",
            "basis": "current_loanable_collection",
        },
        "pagination": {
            "limit": limit if limit is not None else max(len(paged), 1),
            "offset": offset,
            "total": len(rows) if include_total else None,
        },
        "warnings": (
            ["current_metadata"]
            + ["history_completeness_unknown"]
            + (["author_overlap"] if group_by == "author" else [])
            + (["collection_semantics"] if group_by == "collection" else [])
        ),
        "source": "snapshot",
        "snapshot": snapshot_status,
    }


def get_usage_report(
    db: Session,
    *,
    group_by: str = "title",
    report_period: str = "school_year_to_date",
    start_date: date | None = None,
    end_date: date | None = None,
    shelf: list[str] | None = None,
    medium_type: list[str] | None = None,
    level: list[str] | None = None,
    target_audience: list[str] | None = None,
    author: list[str] | None = None,
    collection: list[str] | None = None,
    publication_year_min: int | None = None,
    publication_year_max: int | None = None,
    copy_count_min: float | None = None,
    copy_count_max: float | None = None,
    loan_count_min: float | None = None,
    loan_count_max: float | None = None,
    loan_count_730d_min: float | None = None,
    loan_count_730d_max: float | None = None,
    loan_count_all_min: float | None = None,
    loan_count_all_max: float | None = None,
    rotation_730d_min: float | None = None,
    rotation_730d_max: float | None = None,
    rotation_min: float | None = None,
    rotation_max: float | None = None,
    loan_share_min: float | None = None,
    loan_share_max: float | None = None,
    holdings_share_min: float | None = None,
    holdings_share_max: float | None = None,
    inactive_proportion_min: float | None = None,
    inactive_proportion_max: float | None = None,
    crew_score_min: int | None = None,
    crew_score_max: int | None = None,
    acquired_from: date | None = None,
    acquired_to: date | None = None,
    include_missing_publication_year: bool = False,
    include_missing_acquisition_date: bool = False,
    only_missing_last_inventoried_at: bool = False,
    only_present_publication_year: bool = False,
    only_present_acquisition_date: bool = False,
    only_present_last_inventoried_at: bool = False,
    language: str | None = None,
    condition: str | None = None,
    search: str | None = None,
    search_any: list[str] | None = None,
    search_any_groups: list[dict[str, Any]] | None = None,
    search_fields_any: dict[str, list[str]] | None = None,
    search_fields_any_groups: list[dict[str, list[str]]] | None = None,
    search_fields_all: dict[str, list[str]] | None = None,
    search_field_conditions: list[dict[str, Any]] | None = None,
    search_fields_equal: dict[str, list[str]] | None = None,
    search_fields_exact: dict[str, list[str]] | None = None,
    search_fields_none: dict[str, list[str]] | None = None,
    search_fields_exact_none: dict[str, list[str]] | None = None,
    exclude_filters: dict[str, list[str]] | None = None,
    title_search: str | None = None,
    barcode_constraints: list[list[str]] | None = None,
    barcode_exclusions: list[list[str]] | None = None,
    publication_year_not_equal: list[float] | None = None,
    acquired_not_equal: list[date] | None = None,
    crew_score_not_equal: list[float] | None = None,
    reader_age_not_equal: list[int] | None = None,
    metric_not_equal: dict[str, list[float]] | None = None,
    scope_barcodes: list[str] | None = None,
    sort_by: str = "rotation",
    direction: str = "desc",
    limit: int | None = 50,
    offset: int = 0,
    include_total: bool = True,
    reader_age: list[int] | None = None,
    _snapshot_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return complete aggregates for a filtered subset, then paginate groups."""
    _search_tokens(search)
    for term in search_any or []:
        _search_tokens(term)
    for group in search_any_groups or []:
        for term in group.get("values", []):
            _search_tokens(term)
    _validate_search_fields_any(search_fields_any)
    _validate_search_fields_all(search_fields_all)
    _validate_search_field_conditions(search_field_conditions)
    _validate_search_fields_equal(search_fields_equal)
    _validate_search_fields_exact(search_fields_exact)
    _validate_search_fields_none(search_fields_none)
    _validate_search_fields_exact_none(search_fields_exact_none)
    _search_tokens(title_search)
    scope_barcodes = sorted(
        {str(barcode).strip() for barcode in (scope_barcodes or []) if str(barcode).strip()}
    )
    if len(scope_barcodes) > 10000:
        raise ValueError("At most 10000 barcodes may be selected")
    if group_by not in GROUP_FIELDS:
        raise ValueError("Unsupported group_by")
    reader_age = sorted(set(reader_age or []))
    if sort_by == "crew_score" and group_by != "item":
        raise ValueError("CREW score sorting requires item grouping")
    if sort_by not in {
        "loans",
        "rotation",
        "copies",
        "titles",
        "loan_share",
        "holdings_share",
        "inactive_proportion",
        "crew_score",
        "label",
    }:
        raise ValueError("Unsupported sort_by")
    if direction not in {"asc", "desc"}:
        raise ValueError("Unsupported direction")
    if (limit is not None and not 1 <= limit <= 100) or offset < 0:
        raise ValueError("Invalid pagination")
    if (
        publication_year_min is not None
        and publication_year_max is not None
        and publication_year_min > publication_year_max
    ):
        raise ValueError("Invalid publication year range")
    if acquired_from and acquired_to and acquired_from > acquired_to:
        raise ValueError("Invalid acquisition date range")
    if rotation_min is not None and not 0 <= rotation_min <= 10000:
        raise ValueError("Invalid rotation range")
    if rotation_max is not None and not 0 <= rotation_max <= 10000:
        raise ValueError("Invalid rotation range")
    if rotation_min is not None and rotation_max is not None and rotation_min > rotation_max:
        raise ValueError("Invalid rotation range")
    if (rotation_min is not None or rotation_max is not None) and group_by != "title":
        raise ValueError("Rotation ranges require title grouping")
    metric_ranges = {
        "copy_count": (copy_count_min, copy_count_max),
        "loan_count": (loan_count_min, loan_count_max),
        "loan_count_730d": (loan_count_730d_min, loan_count_730d_max),
        "loan_count_all": (loan_count_all_min, loan_count_all_max),
        "rotation_730d": (rotation_730d_min, rotation_730d_max),
        "loan_share": (loan_share_min, loan_share_max),
        "holdings_share": (holdings_share_min, holdings_share_max),
        "inactive_proportion": (inactive_proportion_min, inactive_proportion_max),
    }
    metric_limits = {
        "copy_count": 1_000_000_000,
        "loan_count": 1_000_000_000,
        "loan_count_730d": 1_000_000_000,
        "loan_count_all": 1_000_000_000,
        "rotation_730d": 10000,
        "loan_share": 1,
        "holdings_share": 1,
        "inactive_proportion": 1,
    }
    for field, (minimum, maximum) in metric_ranges.items():
        upper_limit = metric_limits[field]
        if any(
            value is not None and (not isfinite(value) or value < 0 or value > upper_limit)
            for value in (minimum, maximum)
        ):
            raise ValueError(f"Invalid {field} range")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError(f"Invalid {field} range")
    metric_not_equal = metric_not_equal or {}
    metric_not_equal_limits = {**metric_limits, "rotation": 10000}
    if set(metric_not_equal) - set(metric_not_equal_limits):
        raise ValueError("Unsupported metric not-equal field")
    for field, values in metric_not_equal.items():
        if any(
            not isfinite(value) or value < 0 or value > metric_not_equal_limits[field]
            for value in values
        ):
            raise ValueError(f"Invalid {field} not-equal value")
    if (
        any(value is not None for bounds in metric_ranges.values() for value in bounds)
        or any(metric_not_equal.values())
    ) and group_by == "author":
        raise ValueError("Metric ranges are unavailable for overlapping author groups")
    if metric_not_equal.get("rotation") and group_by != "title":
        raise ValueError("Rotation filters require title grouping")
    if crew_score_min is not None and not 0 <= crew_score_min <= 9:
        raise ValueError("Invalid CREW score range")
    if crew_score_max is not None and not 0 <= crew_score_max <= 9:
        raise ValueError("Invalid CREW score range")
    if (
        crew_score_min is not None
        and crew_score_max is not None
        and crew_score_min > crew_score_max
    ):
        raise ValueError("Invalid CREW score range")
    if (
        crew_score_min is not None or crew_score_max is not None or crew_score_not_equal
    ) and group_by != "item":
        raise ValueError("CREW score ranges require item grouping")
    if (
        only_missing_last_inventoried_at or only_present_last_inventoried_at
    ) and group_by != "item":
        raise ValueError("Missing-inventory filtering requires item grouping")

    filter_values = {
        "shelf": _selected_values(shelf),
        "medium_type": _selected_values(medium_type),
        "level": _selected_values(level),
        "target_audience": _selected_values(target_audience),
        "author": _selected_values(author),
        "collection": _selected_values(collection),
    }
    if set(exclude_filters or {}) - EXCLUDED_FILTER_FIELDS:
        raise ValueError("Unsupported excluded CQL field")
    exclude_filter_values = {
        field: _selected_values(values) for field, values in (exclude_filters or {}).items()
    }
    if any(len(values) > MAX_FILTER_VALUES for values in filter_values.values()):
        raise ValueError(f"At most {MAX_FILTER_VALUES} values may be selected per filter")

    from ..usage_snapshot import get_usage_snapshot_status, usage_analytics_connection

    snapshot_status = _snapshot_status or get_usage_snapshot_status(db)
    if not snapshot_status["available"]:
        raise RuntimeError("The published usage analytics database is unavailable")
    reference_date = date.fromisoformat(snapshot_status["reference_date"])
    period_context = resolve_report_period(
        db, report_period, start_date, end_date, observed_at=reference_date
    )
    resolved_start = period_context.start_date
    resolved_end = period_context.end_date_exclusive
    resolved_period_name = period_context.name
    with usage_analytics_connection(db) as analytics_connection:
        if analytics_connection is None:
            raise RuntimeError("The published usage analytics database is unavailable")
        return _get_snapshot_usage_report(
            db,
            analytics_connection=analytics_connection,
            group_by=group_by,
            snapshot_period=(
                report_period if report_period in SNAPSHOT_PERIOD_COLUMNS else "custom"
            ),
            period_label=resolved_period_name,
            start_date=resolved_start,
            end_date=resolved_end,
            filter_values=filter_values,
            exclude_filter_values=exclude_filter_values,
            publication_year_min=publication_year_min,
            publication_year_max=publication_year_max,
            acquired_from=acquired_from,
            acquired_to=acquired_to,
            include_missing_publication_year=include_missing_publication_year,
            include_missing_acquisition_date=include_missing_acquisition_date,
            only_missing_last_inventoried_at=only_missing_last_inventoried_at,
            only_present_publication_year=only_present_publication_year,
            only_present_acquisition_date=only_present_acquisition_date,
            only_present_last_inventoried_at=only_present_last_inventoried_at,
            language=language,
            condition=condition,
            crew_score_min=crew_score_min,
            crew_score_max=crew_score_max,
            report_search=search,
            report_search_any=search_any,
            report_search_any_groups=search_any_groups,
            report_search_fields_any=search_fields_any,
            report_search_fields_any_groups=search_fields_any_groups,
            report_search_fields_all=search_fields_all,
            report_search_field_conditions=search_field_conditions,
            report_search_fields_equal=search_fields_equal,
            report_search_fields_exact=search_fields_exact,
            report_search_fields_none=search_fields_none,
            report_search_fields_exact_none=search_fields_exact_none,
            title_search=title_search,
            barcode_constraints=barcode_constraints,
            barcode_exclusions=barcode_exclusions,
            scope_barcodes=scope_barcodes,
            publication_year_not_equal=publication_year_not_equal,
            acquired_not_equal=acquired_not_equal,
            crew_score_not_equal=crew_score_not_equal,
            reader_age_not_equal=reader_age_not_equal,
            rotation_min=rotation_min,
            rotation_max=rotation_max,
            metric_ranges=metric_ranges,
            metric_not_equal=metric_not_equal,
            sort_by=sort_by,
            direction=direction,
            limit=limit,
            offset=offset,
            include_total=include_total,
            snapshot_status=snapshot_status,
            reader_age=reader_age,
        )
