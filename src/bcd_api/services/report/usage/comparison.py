"""Comparison orchestration and result merging for Usage reports."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..periods import previous_year_window, resolve_report_period
from ._common import (
    GROUP_FIELDS,
    _append_crew_score_criteria,
    _date_bound,
    _selected_values,
    _snapshot_filter_clause,
    _validate_search_field_conditions,
    normalize_label,
)
from .report import get_usage_report


def _comparison_windows(current_window: Any, previous_window: Any) -> list[tuple[date, date]]:
    current_start = current_window.start_date
    current_end = current_window.end_date_exclusive
    previous_start = previous_window.start_date
    if any(
        value is None
        for value in (
            current_start,
            current_end,
            previous_start,
            previous_window.end_date_exclusive,
        )
    ):
        raise ValueError("Comparison trend requires complete date ranges")

    older_window, newer_window = (
        (current_window, previous_window)
        if (current_start, current_end) <= (previous_start, previous_window.end_date_exclusive)
        else (previous_window, current_window)
    )
    older_start = older_window.start_date
    newer_start = newer_window.start_date
    window_days = max(1, (current_end - current_start).days)
    starts = [older_start]
    cursor = older_start
    while True:
        next_start = cursor + timedelta(days=window_days)
        if next_start >= newer_start:
            break
        starts.append(next_start)
        cursor = next_start
    if starts[-1] != newer_start or len(starts) == 1:
        starts.append(newer_start)

    windows = []
    for index, start in enumerate(starts):
        if index == 0:
            end = older_window.end_date_exclusive
        elif index == len(starts) - 1:
            end = newer_window.end_date_exclusive
        else:
            end = start + timedelta(days=window_days)
        windows.append((start, end))
    return windows


def _comparison_trends(
    db: Session,
    *,
    group_by: str,
    group_keys: list[str],
    windows: list[tuple[date, date]],
    filters: dict[str, Any],
    reader_age: list[int],
) -> dict[str, list[dict[str, Any]]]:
    if not group_keys or not windows:
        return {}

    from ..usage_snapshot import AGE_LOAN_DATES_TABLE, LOAN_DATES_TABLE, usage_analytics_connection

    filter_values = {
        field: _selected_values(filters.get(field))
        for field in ("shelf", "medium_type", "level", "target_audience", "author", "collection")
    }
    where_sql, where_params = _snapshot_filter_clause(
        filter_values,
        exclude_filters=filters["exclude_filters"],
        publication_year_min=filters["publication_year_min"],
        publication_year_max=filters["publication_year_max"],
        acquired_from=filters["acquired_from"],
        acquired_to=filters["acquired_to"],
        include_missing_publication_year=filters["include_missing_publication_year"],
        include_missing_acquisition_date=filters["include_missing_acquisition_date"],
        only_missing_last_inventoried_at=filters["only_missing_last_inventoried_at"],
        language=filters["language"],
        condition=filters["condition"],
        report_search=filters["search"],
        report_search_any=filters["search_any"],
        report_search_any_groups=filters["search_any_groups"],
        report_search_fields_any=filters["search_fields_any"],
        report_search_fields_any_groups=filters["search_fields_any_groups"],
        report_search_fields_all=filters["search_fields_all"],
        report_search_field_conditions=filters["search_field_conditions"],
        report_search_fields_equal=filters["search_fields_equal"],
        report_search_fields_exact=filters["search_fields_exact"],
        report_search_fields_none=filters["search_fields_none"],
        report_search_fields_exact_none=filters["search_fields_exact_none"],
        title_search=filters["title_search"],
        barcode_constraints=filters["barcode_constraints"],
        barcode_exclusions=filters["barcode_exclusions"],
        scope_barcodes=filters["scope_barcodes"],
        publication_year_not_equal=filters["publication_year_not_equal"],
        acquired_not_equal=filters["acquired_not_equal"],
        crew_score_not_equal=filters["crew_score_not_equal"],
        reader_age_not_equal=filters["reader_age_not_equal"],
        report_start_date=windows[0][0],
        report_end_date=windows[-1][1],
        only_present_publication_year=filters["only_present_publication_year"],
        only_present_acquisition_date=filters["only_present_acquisition_date"],
        only_present_last_inventoried_at=filters["only_present_last_inventoried_at"],
    )
    where_sql, where_params = _append_crew_score_criteria(
        where_sql,
        list(where_params),
        crew_score_min=filters["crew_score_min"],
        crew_score_max=filters["crew_score_max"],
    )
    group_expressions = {
        "item": "CAST(f.item_pk AS TEXT)",
        "title": "CAST(f.title_id AS TEXT)",
        "shelf": "f.shelf_key",
        "medium_type": "f.medium_type_key",
        "level": "f.level_key",
        "target_audience": "f.target_audience_key",
        "collection": "f.collection_key",
    }
    group_expression = group_expressions.get(group_by)
    if group_by == "author":
        group_rows_sql = (
            "group_rows AS MATERIALIZED ("
            "SELECT f.item_pk, f.title_id, json_extract(a.value, '$.key') AS group_key "
            "FROM filtered_facts AS f JOIN json_each(f.author_pairs_json) AS a "
            "UNION ALL SELECT f.item_pk, f.title_id, '__missing__' AS group_key "
            "FROM filtered_facts AS f WHERE json_array_length(f.author_pairs_json)=0)"
        )
        filtered_columns = "f.item_pk, f.title_id, f.author_pairs_json"
    elif group_expression:
        group_rows_sql = (
            "group_rows AS MATERIALIZED ("
            "SELECT f.item_pk, f.title_id, f.group_key FROM filtered_facts AS f)"
        )
        filtered_columns = f"f.item_pk, f.title_id, {group_expression} AS group_key"
    else:
        raise ValueError("Unsupported comparison grouping")

    trend_points: dict[str, list[dict[str, Any]]] = {
        key: [
            {
                "start_date": start.isoformat(),
                "end_date": (end - timedelta(days=1)).isoformat(),
                "loan_count": 0,
                "rotation": None,
                "loan_share": None,
                "inactive_proportion": None,
            }
            for start, end in windows
        ]
        for key in group_keys
    }
    age_values = sorted(set(reader_age))
    loan_table = AGE_LOAN_DATES_TABLE if age_values else LOAN_DATES_TABLE
    age_filter = (
        "WHERE reader_age IN (SELECT CAST(value AS INTEGER) FROM json_each(?))"
        if age_values
        else ""
    )
    window_rows = [
        (index, _date_bound(start), _date_bound(end)) for index, (start, end) in enumerate(windows)
    ]

    with usage_analytics_connection(db) as connection:
        if connection is None:
            raise RuntimeError("The published usage analytics database is unavailable")
        connection.exec_driver_sql("DROP TABLE IF EXISTS temp.bcd_usage_comparison_windows")
        connection.exec_driver_sql(
            "CREATE TEMP TABLE bcd_usage_comparison_windows ("
            "bucket_index INTEGER PRIMARY KEY, start_date TEXT NOT NULL, end_date TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO temp.bcd_usage_comparison_windows VALUES (?, ?, ?)",
            window_rows,
        )
        query = (
            "WITH filtered_facts AS MATERIALIZED ("
            f"SELECT {filtered_columns if group_by == 'author' else 'f.item_pk, f.title_id, ' + group_expression + ' AS group_key'} "
            f"FROM main.bcd_usage_facts AS f WHERE {where_sql}), "
            + group_rows_sql
            + ", selected_groups AS MATERIALIZED ("
            "SELECT item_pk, title_id, group_key FROM group_rows "
            "WHERE group_key IN (SELECT value FROM json_each(?))), "
            "group_counts AS (SELECT group_key, COUNT(DISTINCT item_pk) AS copy_count "
            "FROM selected_groups GROUP BY group_key), "
            f"loan_source AS (SELECT item_pk, checkout_date FROM main.{loan_table} {age_filter}), "
            "group_loans AS (SELECT w.bucket_index, g.group_key, COUNT(*) AS loan_count, "
            "COUNT(DISTINCT g.item_pk) AS used_copy_count "
            "FROM temp.bcd_usage_comparison_windows AS w "
            "JOIN loan_source AS l ON l.checkout_date>=w.start_date AND l.checkout_date<w.end_date "
            "JOIN selected_groups AS g ON g.item_pk=l.item_pk "
            "GROUP BY w.bucket_index, g.group_key), "
            "scope_loans AS (SELECT w.bucket_index, COUNT(*) AS loan_count "
            "FROM temp.bcd_usage_comparison_windows AS w "
            "JOIN loan_source AS l ON l.checkout_date>=w.start_date AND l.checkout_date<w.end_date "
            "JOIN (SELECT DISTINCT item_pk FROM filtered_facts) AS f ON f.item_pk=l.item_pk "
            "GROUP BY w.bucket_index) "
            "SELECT w.bucket_index, c.group_key, c.copy_count, "
            "COALESCE(g.loan_count,0), COALESCE(g.used_copy_count,0), "
            "COALESCE(s.loan_count,0) FROM temp.bcd_usage_comparison_windows AS w "
            "CROSS JOIN group_counts AS c "
            "LEFT JOIN group_loans AS g ON g.bucket_index=w.bucket_index AND g.group_key=c.group_key "
            "LEFT JOIN scope_loans AS s ON s.bucket_index=w.bucket_index "
            "ORDER BY w.bucket_index, c.group_key"
        )
        params = [*where_params, json.dumps(group_keys)]
        if age_values:
            params.append(json.dumps(age_values))
        rows = connection.exec_driver_sql(query, tuple(params)).all()

    for bucket_index, group_key, copy_count, loan_count, used_copy_count, total_loans in rows:
        key = str(group_key)
        point = trend_points.get(key, [])[bucket_index]
        copies = int(copy_count or 0)
        loans = int(loan_count or 0)
        used_copies = int(used_copy_count or 0)
        total = int(total_loans or 0)
        point["loan_count"] = loans
        point["rotation"] = loans / copies if copies else None
        point["loan_share"] = None if group_by == "author" or not total else loans / total
        point["inactive_proportion"] = max(0, copies - used_copies) / copies if copies else None
    return trend_points


def get_usage_comparison(
    db: Session,
    *,
    group_by: str = "medium_type",
    sort_by: str = "label",
    direction: str = "asc",
    limit: int | None = 50,
    offset: int = 0,
    copy_count_min: float | None = None,
    copy_count_max: float | None = None,
    loan_count_730d_min: float | None = None,
    loan_count_730d_max: float | None = None,
    loan_count_all_min: float | None = None,
    loan_count_all_max: float | None = None,
    rotation_730d_min: float | None = None,
    rotation_730d_max: float | None = None,
    only_missing_last_inventoried_at: bool = False,
    shelf: list[str] | None = None,
    medium_type: list[str] | None = None,
    level: list[str] | None = None,
    target_audience: list[str] | None = None,
    author: list[str] | None = None,
    collection: list[str] | None = None,
    publication_year_min: int | None = None,
    publication_year_max: int | None = None,
    crew_score_min: int | None = None,
    crew_score_max: int | None = None,
    acquired_from: date | None = None,
    acquired_to: date | None = None,
    include_missing_publication_year: bool = False,
    include_missing_acquisition_date: bool = False,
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
    only_present_publication_year: bool = False,
    only_present_acquisition_date: bool = False,
    only_present_last_inventoried_at: bool = False,
    scope_barcodes: list[str] | None = None,
    report_period: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    comparison_mode: str | None = None,
    current_start_date: date | None = None,
    current_end_date: date | None = None,
    previous_start_date: date | None = None,
    previous_end_date: date | None = None,
    reader_age: list[int] | None = None,
    _snapshot_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare the current school-year-to-date window with its calendar-year shift."""
    if group_by not in GROUP_FIELDS:
        raise ValueError("Unsupported group_by")
    reader_age = sorted(set(reader_age or []))
    if sort_by not in {
        "loans",
        "previous_loans",
        "loan_change",
        "rotation",
        "copies",
        "titles",
        "label",
    }:
        raise ValueError("Unsupported sort_by")
    if direction not in {"asc", "desc"}:
        raise ValueError("Unsupported direction")
    if (limit is not None and not 1 <= limit <= 100) or offset < 0:
        raise ValueError("Invalid pagination")
    from ..usage_snapshot import get_usage_snapshot_status

    snapshot_status = _snapshot_status or get_usage_snapshot_status(db)
    if not snapshot_status["available"]:
        raise RuntimeError("The published usage analytics database is unavailable")
    observation = date.fromisoformat(snapshot_status["reference_date"])
    comparison_dates = (
        current_start_date,
        current_end_date,
        previous_start_date,
        previous_end_date,
    )
    has_selected_current_period = report_period is not None
    uses_default_periods = False
    if comparison_mode not in {None, "same_period_last_year", "custom"}:
        raise ValueError("Unsupported comparison mode")
    if has_selected_current_period:
        if comparison_mode is None:
            raise ValueError("A comparison mode is required with a selected period")
        if any(value is not None for value in comparison_dates[:2]):
            raise ValueError("Use either the selected period or explicit current dates")
        if report_period is None:
            raise ValueError("A report period is required")
        current_window = resolve_report_period(
            db, report_period, start_date, end_date, observed_at=observation
        )
        if current_window.start_date is None or current_window.end_date_exclusive is None:
            raise ValueError("Comparison requires a current period with complete dates")
        if comparison_mode == "same_period_last_year":
            if previous_start_date is not None or previous_end_date is not None:
                raise ValueError("Same-period comparison does not accept custom period B dates")
            previous_window = previous_year_window(current_window)
        else:
            if previous_start_date is None or previous_end_date is None:
                raise ValueError("Custom comparison requires complete dates for period B")
            if previous_start_date > previous_end_date:
                raise ValueError("Comparison period start dates must not follow their end dates")
            previous_window = resolve_report_period(
                db, "custom", previous_start_date, previous_end_date, observed_at=observation
            )
    elif comparison_mode is not None:
        raise ValueError("A selected period is required with a comparison mode")
    elif start_date is not None or end_date is not None:
        raise ValueError("A selected current period is required with start_date or end_date")
    elif any(value is not None for value in comparison_dates):
        if any(value is None for value in comparison_dates):
            raise ValueError("Both comparison periods require complete start and end dates")
        if current_start_date > current_end_date or previous_start_date > previous_end_date:
            raise ValueError("Comparison period start dates must not follow their end dates")
        current_window = resolve_report_period(
            db, "custom", current_start_date, current_end_date, observed_at=observation
        )
        previous_window = resolve_report_period(
            db, "custom", previous_start_date, previous_end_date, observed_at=observation
        )
    else:
        uses_default_periods = True
        current_window = resolve_report_period(db, "school_year_to_date", observed_at=observation)
        if current_window.start_date is None or current_window.end_date_exclusive is None:
            raise ValueError("School year comparison requires resolved date bounds")
        previous_window = previous_year_window(current_window)
    filters = {
        "shelf": shelf,
        "medium_type": medium_type,
        "level": level,
        "target_audience": target_audience,
        "author": author,
        "collection": collection,
        "publication_year_min": publication_year_min,
        "publication_year_max": publication_year_max,
        "copy_count_min": copy_count_min,
        "copy_count_max": copy_count_max,
        "loan_count_730d_min": loan_count_730d_min,
        "loan_count_730d_max": loan_count_730d_max,
        "loan_count_all_min": loan_count_all_min,
        "loan_count_all_max": loan_count_all_max,
        "rotation_730d_min": rotation_730d_min,
        "rotation_730d_max": rotation_730d_max,
        "crew_score_min": crew_score_min,
        "crew_score_max": crew_score_max,
        "acquired_from": acquired_from,
        "acquired_to": acquired_to,
        "include_missing_publication_year": include_missing_publication_year,
        "include_missing_acquisition_date": include_missing_acquisition_date,
        "only_missing_last_inventoried_at": only_missing_last_inventoried_at,
        "only_present_publication_year": only_present_publication_year,
        "only_present_acquisition_date": only_present_acquisition_date,
        "only_present_last_inventoried_at": only_present_last_inventoried_at,
        "language": language,
        "condition": condition,
        "search": search,
        "search_any": search_any,
        "search_any_groups": search_any_groups,
        "search_fields_any": search_fields_any,
        "search_fields_any_groups": search_fields_any_groups,
        "search_fields_all": search_fields_all,
        "search_field_conditions": search_field_conditions,
        "search_fields_equal": search_fields_equal,
        "search_fields_exact": search_fields_exact,
        "search_fields_none": search_fields_none,
        "search_fields_exact_none": search_fields_exact_none,
        "exclude_filters": exclude_filters or {},
        "title_search": title_search,
        "barcode_constraints": barcode_constraints,
        "barcode_exclusions": barcode_exclusions,
        "publication_year_not_equal": publication_year_not_equal,
        "acquired_not_equal": acquired_not_equal,
        "crew_score_not_equal": crew_score_not_equal,
        "reader_age_not_equal": reader_age_not_equal,
        "scope_barcodes": scope_barcodes,
        "reader_age": reader_age,
    }
    _validate_search_field_conditions(search_field_conditions)

    def report_for(
        start: date,
        end: date,
        report_group_by: str,
        report_period: str = "custom",
    ) -> dict[str, Any]:
        return get_usage_report(
            db,
            group_by=report_group_by,
            report_period=report_period,
            **({} if report_period != "custom" else {"start_date": start, "end_date": end}),
            sort_by="label",
            direction="asc",
            limit=None,
            offset=0,
            _snapshot_status=snapshot_status,
            **filters,
        )

    current_report = report_for(
        current_window.start_date,
        current_window.end_date_exclusive - timedelta(days=1),
        group_by,
    )
    previous_report = report_for(
        previous_window.start_date,
        previous_window.end_date_exclusive - timedelta(days=1),
        group_by,
    )

    def metric(source: dict[str, Any]) -> dict[str, int]:
        return {
            "loan_count": int(source["loan_count"]),
            "used_copy_count": int(source["used_copy_count"]),
            "used_title_count": int(source["used_title_count"]),
        }

    def change(current: int, previous: int) -> dict[str, int | float | None]:
        difference = current - previous
        return {
            "count": difference,
            "percent": difference / previous if previous else None,
        }

    current_metric = metric(current_report["summary"])
    previous_metric = metric(previous_report["summary"])
    current_is_older = (current_window.start_date, current_window.end_date_exclusive) <= (
        previous_window.start_date,
        previous_window.end_date_exclusive,
    )
    older_metric, newer_metric = (
        (current_metric, previous_metric) if current_is_older else (previous_metric, current_metric)
    )
    all_keys = {
        group["key"] for report in (current_report, previous_report) for group in report["groups"]
    }
    current_groups = {group["key"]: group for group in current_report["groups"]}
    previous_groups = {group["key"]: group for group in previous_report["groups"]}

    def grid_value(source: dict[str, Any] | None) -> dict[str, Any]:
        if source is None:
            return {
                "title_count": 0,
                "copy_count": 0,
                "loan_count": 0,
                "rotation": None,
                "loan_share": None,
                "holdings_share": None,
                "inactive_proportion": None,
                "crew_score": None,
            }
        return {
            "title_count": int(source["title_count"]),
            "copy_count": int(source["copy_count"]),
            "loan_count": int(source["loan_count"]),
            "rotation": source["rotation"],
            "loan_share": source["loan_share"],
            "holdings_share": source["holdings_share"],
            "inactive_proportion": source["inactive_proportion"],
            "crew_score": source.get("crew_score"),
        }

    grid_groups = []
    for key in all_keys:
        current_group = current_groups.get(key)
        previous_group = previous_groups.get(key)
        current_values = grid_value(current_group)
        previous_values = grid_value(previous_group)
        chronological_change = (
            previous_values["loan_count"] - current_values["loan_count"]
            if current_is_older
            else current_values["loan_count"] - previous_values["loan_count"]
        )
        grid_groups.append(
            {
                "key": key,
                "label": (current_group["label"] if current_group else previous_group["label"]),
                "title": (
                    current_group.get("title")
                    if current_group and current_group.get("title")
                    else previous_group.get("title") if previous_group else None
                ),
                "title_id": (current_group or previous_group or {}).get("title_id"),
                "authors": (current_group or previous_group or {}).get("authors", []),
                "medium_type": (current_group or previous_group or {}).get("medium_type"),
                "collection": (current_group or previous_group or {}).get("collection"),
                "series_number": (current_group or previous_group or {}).get("series_number"),
                "item_id": (current_group or previous_group or {}).get("item_id"),
                "current": current_values,
                "previous": previous_values,
                "loan_change": chronological_change,
            }
        )
    sort_fields = {
        "loans": "loan_count",
        "rotation": "rotation",
        "copies": "copy_count",
        "titles": "title_count",
    }
    if sort_by == "label":
        grid_groups.sort(key=lambda group: group["key"])
        grid_groups.sort(
            key=lambda group: (
                normalize_label(group["label"]),
                group["key"],
            ),
            reverse=direction == "desc",
        )
    else:
        if sort_by == "previous_loans":

            def sort_value(group: dict[str, Any]) -> int:
                return group["previous"]["loan_count"]

        elif sort_by == "loan_change":

            def sort_value(group: dict[str, Any]) -> int:
                return group["loan_change"]

        else:
            sort_field = sort_fields[sort_by]

            def sort_value(group: dict[str, Any]) -> int | float | None:
                return group["current"][sort_field]

        grid_groups.sort(key=lambda group: group["key"])
        grid_groups.sort(
            key=lambda group: (
                sort_value(group)
                if sort_value(group) is not None
                else (float("-inf") if direction == "desc" else float("inf"))
            ),
            reverse=direction == "desc",
        )
    for index, group in enumerate(grid_groups, start=1):
        group["rank"] = index
    grid_pagination = {
        "limit": limit,
        "offset": offset,
        "total": len(grid_groups),
    }
    paged_grid_groups = (
        grid_groups[offset:] if limit is None else grid_groups[offset : offset + limit]
    )
    trends = {}
    if limit is not None:
        trend_windows = _comparison_windows(current_window, previous_window)
        trends = _comparison_trends(
            db,
            group_by=group_by,
            group_keys=[group["key"] for group in paged_grid_groups],
            windows=trend_windows,
            filters=filters,
            reader_age=reader_age,
        )
    for group in paged_grid_groups:
        group["trend"] = trends.get(group["key"], [])
        if group["trend"]:
            for point, values in (
                (
                    group["trend"][0],
                    group["current"] if current_is_older else group["previous"],
                ),
                (
                    group["trend"][-1],
                    group["previous"] if current_is_older else group["current"],
                ),
            ):
                point["loan_count"] = values["loan_count"]
                point["rotation"] = values["rotation"]
                point["loan_share"] = values["loan_share"]
                point["inactive_proportion"] = values["inactive_proportion"]

    warnings = list(
        dict.fromkeys(
            warning
            for report in (current_report, previous_report)
            for warning in report["warnings"]
        )
    )
    return {
        "current_period": {
            **current_window.as_dict(),
            "name": (
                "current_school_year_to_date" if uses_default_periods else current_window.name
            ),
        },
        "previous_period": previous_window.as_dict(),
        "current": current_metric,
        "previous": previous_metric,
        "changes": {
            field: change(newer_metric[field], older_metric[field]) for field in current_metric
        },
        "groups": paged_grid_groups,
        "group_by": group_by,
        "sort_by": sort_by,
        "pagination": grid_pagination,
        "attribution": current_report["attribution"],
        "warnings": warnings,
    }
