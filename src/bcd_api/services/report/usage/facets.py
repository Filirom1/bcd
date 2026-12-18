"""Bounded facet-option queries over the published Usage snapshot."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..periods import resolve_report_period
from ._common import (
    EXCLUDED_FILTER_FIELDS,
    FACET_FIELDS,
    GROUP_FIELDS,
    MAX_FILTER_VALUES,
    MISSING_KEY,
    SNAPSHOT_PERIOD_COLUMNS,
    _append_crew_score_criteria,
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
    normalize_search_text,
)


def get_usage_facet_options(
    db: Session,
    field: str,
    *,
    search: str = "",
    report_search: str | None = None,
    report_search_any: list[str] | None = None,
    report_search_any_groups: list[dict[str, Any]] | None = None,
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
    scope_barcodes: list[str] | None = None,
    limit: int = 100,
    offset: int = 0,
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
    only_missing_last_inventoried_at: bool = False,
    only_present_publication_year: bool = False,
    only_present_acquisition_date: bool = False,
    only_present_last_inventoried_at: bool = False,
    language: str | None = None,
    condition: str | None = None,
    report_period: str = "all",
    start_date: date | None = None,
    end_date: date | None = None,
    group_by: str = "title",
    facet_metric: str = "copy_count",
    sort_by_metric: bool = False,
    previous_start_date: date | None = None,
    previous_end_date: date | None = None,
    reader_age: list[int] | None = None,
    _snapshot_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return bounded facet options over the selected report scope."""
    if field not in FACET_FIELDS:
        raise ValueError("Unsupported facet field")
    if facet_metric not in {
        "copy_count",
        "title_count",
        "loan_count",
        "previous_loan_count",
        "loan_change",
        "rotation",
        "loan_share",
        "holdings_share",
        "inactive_proportion",
        "crew_score",
    }:
        raise ValueError("Unsupported facet metric")
    if facet_metric in {"previous_loan_count", "loan_change"} and (
        previous_start_date is None or previous_end_date is None
    ):
        raise ValueError("Previous-period facet metrics require a complete comparison period")
    if previous_start_date and previous_end_date and previous_start_date > previous_end_date:
        raise ValueError("Invalid previous comparison period")
    if facet_metric == "crew_score" and group_by != "item":
        raise ValueError("The CREW score metric requires item grouping")
    reader_age = sorted(set(reader_age or []))
    if field == "crew_score" and group_by != "item":
        raise ValueError("The crew_score facet requires item grouping")
    if only_missing_last_inventoried_at and group_by != "item":
        raise ValueError("Missing-inventory filtering requires item grouping")
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Invalid facet pagination")
    if (
        publication_year_min is not None
        and publication_year_max is not None
        and publication_year_min > publication_year_max
    ):
        raise ValueError("Invalid publication year range")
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
    if (crew_score_min is not None or crew_score_max is not None) and group_by != "item":
        raise ValueError("CREW score ranges require item grouping")
    if acquired_from and acquired_to and acquired_from > acquired_to:
        raise ValueError("Invalid acquisition date range")
    if group_by not in GROUP_FIELDS:
        raise ValueError("Unsupported grouping")
    _search_tokens(report_search)
    for term in report_search_any or []:
        _search_tokens(term)
    for group in report_search_any_groups or []:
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
    filters = {
        "shelf": _selected_values(shelf),
        "medium_type": _selected_values(medium_type),
        "level": _selected_values(level),
        "target_audience": _selected_values(target_audience),
        "author": _selected_values(author),
        "collection": _selected_values(collection),
    }
    if set(exclude_filters or {}) - EXCLUDED_FILTER_FIELDS:
        raise ValueError("Unsupported excluded CQL field")
    excluded_values = {
        key: _selected_values(values) for key, values in (exclude_filters or {}).items()
    }
    if any(len(values) > MAX_FILTER_VALUES for values in filters.values()):
        raise ValueError(f"At most {MAX_FILTER_VALUES} values may be selected per filter")
    scope_barcodes = sorted(
        {str(barcode).strip() for barcode in (scope_barcodes or []) if str(barcode).strip()}
    )
    if len(scope_barcodes) > 10000:
        raise ValueError("At most 10000 barcodes may be selected")
    filters.pop(field, None)
    if field == "language":
        language = None
    elif field == "condition":
        condition = None
    facet_publication_year_min = None if field == "publication_year" else publication_year_min
    facet_publication_year_max = None if field == "publication_year" else publication_year_max
    facet_acquired_from = None if field == "acquisition_year" else acquired_from
    facet_acquired_to = None if field == "acquisition_year" else acquired_to
    facet_missing_publication_year = (
        False if field == "publication_year" else include_missing_publication_year
    )
    facet_missing_acquisition_date = (
        False if field == "acquisition_year" else include_missing_acquisition_date
    )
    facet_crew_score_min = None if field == "crew_score" else crew_score_min
    facet_crew_score_max = None if field == "crew_score" else crew_score_max
    facet_publication_year_not_equal = (
        None if field == "publication_year" else publication_year_not_equal
    )
    facet_acquired_not_equal = None if field == "acquisition_year" else acquired_not_equal
    facet_crew_score_not_equal = None if field == "crew_score" else crew_score_not_equal
    facet_missing_last_inventoried = (
        False if field == "last_inventoried_at" else only_missing_last_inventoried_at
    )
    facet_present_last_inventoried = (
        False if field == "last_inventoried_at" else only_present_last_inventoried_at
    )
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
    needle = normalize_search_text(search)
    found: dict[str, dict[str, Any]] = {}
    facts_table = "main.bcd_usage_facts"
    where_sql, where_params = _snapshot_filter_clause(
        filters,
        exclude_filters=excluded_values,
        publication_year_min=facet_publication_year_min,
        publication_year_max=facet_publication_year_max,
        acquired_from=facet_acquired_from,
        acquired_to=facet_acquired_to,
        publication_year_not_equal=facet_publication_year_not_equal,
        acquired_not_equal=facet_acquired_not_equal,
        crew_score_not_equal=facet_crew_score_not_equal,
        reader_age_not_equal=reader_age_not_equal,
        report_start_date=resolved_start,
        report_end_date=resolved_end,
        include_missing_publication_year=facet_missing_publication_year,
        only_present_publication_year=(
            False if field == "publication_year" else only_present_publication_year
        ),
        include_missing_acquisition_date=facet_missing_acquisition_date,
        only_present_acquisition_date=(
            False if field == "acquisition_year" else only_present_acquisition_date
        ),
        only_missing_last_inventoried_at=facet_missing_last_inventoried,
        only_present_last_inventoried_at=facet_present_last_inventoried,
        language=language,
        condition=condition,
        report_search=report_search,
        report_search_any=report_search_any,
        report_search_any_groups=report_search_any_groups,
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
    )
    where_params = list(where_params)
    where_sql, where_params = _append_crew_score_criteria(
        where_sql,
        where_params,
        crew_score_min=facet_crew_score_min,
        crew_score_max=facet_crew_score_max,
    )
    if reader_age and field != "reader_age":
        age_conditions = ["a.reader_age IN (" + ",".join("?" for _ in reader_age) + ")"]
        age_params: list[Any] = list(reader_age)
        if resolved_start is not None:
            age_conditions.append("a.checkout_date>=?")
            age_params.append(_date_bound(resolved_start))
        if resolved_end is not None:
            age_conditions.append("a.checkout_date<?")
            age_params.append(_date_bound(resolved_end))
        where_sql += (
            " AND EXISTS (SELECT 1 FROM main.bcd_usage_age_loan_dates AS a "
            f"WHERE a.item_pk=f.item_pk AND {' AND '.join(age_conditions)})"
        )
        where_params.extend(age_params)
    needs_period_loans = facet_metric in {
        "loan_count",
        "previous_loan_count",
        "loan_change",
        "rotation",
        "loan_share",
        "inactive_proportion",
    }
    period_ctes: list[str] = []
    period_cte_params: list[str] = []
    period_joins: list[str] = []

    def add_period_cte(name: str, start: date | None, end: date | None) -> str:
        conditions = []
        if start is not None:
            conditions.append("checkout_date>=?")
            period_cte_params.append(_date_bound(start))
        if end is not None:
            conditions.append("checkout_date<?")
            period_cte_params.append(_date_bound(end))
        period_ctes.append(
            f"{name} AS MATERIALIZED (SELECT item_pk, COUNT(*) AS loan_count "
            "FROM main.bcd_usage_loan_dates WHERE "
            + (" AND ".join(conditions) if conditions else "1=1")
            + " GROUP BY item_pk)"
        )
        return name

    if facet_metric in {"previous_loan_count", "loan_change"}:
        previous_table = add_period_cte(
            "previous_period_loans", previous_start_date, previous_end_date + timedelta(days=1)
        )
        period_joins.append(
            f" LEFT JOIN {previous_table} AS previous_period ON previous_period.item_pk=f.item_pk"
        )
        previous_expression = "COALESCE(previous_period.loan_count, 0)"
        if facet_metric == "previous_loan_count":
            period_loan_expression = previous_expression
        else:
            current_columns = SNAPSHOT_PERIOD_COLUMNS.get(report_period)
            if current_columns:
                current_expression = f"COALESCE(f.{current_columns[0]}, 0)"
            else:
                current_table = add_period_cte("current_period_loans", resolved_start, resolved_end)
                period_joins.append(
                    f" LEFT JOIN {current_table} AS current_period ON current_period.item_pk=f.item_pk"
                )
                current_expression = "COALESCE(current_period.loan_count, 0)"
            period_loan_expression = f"({previous_expression} - {current_expression})"
    elif needs_period_loans:
        period_columns = SNAPSHOT_PERIOD_COLUMNS.get(report_period)
        if period_columns:
            period_loan_expression = f"COALESCE(f.{period_columns[0]}, 0)"
        else:
            current_table = add_period_cte("period_loans", resolved_start, resolved_end)
            period_joins.append(f" LEFT JOIN {current_table} AS period ON period.item_pk=f.item_pk")
            period_loan_expression = "COALESCE(period.loan_count, 0)"
    else:
        period_loan_expression = "0"

    base_cte = (
        "base AS MATERIALIZED (SELECT f.*, "
        f"{period_loan_expression} AS facet_loan_count FROM {facts_table} AS f"
        f"{' '.join(period_joins)} WHERE {where_sql})"
    )
    totals_cte = (
        "scope_totals AS (SELECT COUNT(DISTINCT item_pk) AS scope_copy_count, "
        "COUNT(DISTINCT title_id) AS scope_title_count, "
        "SUM(facet_loan_count) AS scope_loan_count, "
        "SUM(CASE WHEN facet_loan_count=0 THEN 1 ELSE 0 END) AS scope_inactive_count "
        "FROM base)"
    )
    age_cte = ""
    age_params: list[str] = []
    if field == "reader_age":
        age_conditions = ["reader_age IS NOT NULL"]
        if resolved_start is not None:
            age_conditions.append("checkout_date>=?")
            age_params.append(_date_bound(resolved_start))
        if resolved_end is not None:
            age_conditions.append("checkout_date<?")
            age_params.append(_date_bound(resolved_end))
        age_cte = (
            "age_options AS MATERIALIZED (SELECT item_pk, reader_age, COUNT(*) AS age_loans "
            "FROM main.bcd_usage_age_loan_dates WHERE "
            + " AND ".join(age_conditions)
            + " GROUP BY item_pk, reader_age)"
        )
        source_cte = (
            "facet_source AS MATERIALIZED (SELECT b.item_pk, b.title_id, b.crew_score, "
            "CAST(a.reader_age AS TEXT) AS option_key, CAST(a.reader_age AS TEXT) AS option_label, "
            "a.age_loans AS facet_loan_count FROM base AS b JOIN age_options AS a "
            "ON a.item_pk=b.item_pk)"
        )
    elif field == "author":
        source_cte = (
            "facet_source AS MATERIALIZED ("
            "SELECT DISTINCT b.item_pk, b.title_id, b.crew_score, b.facet_loan_count, "
            "json_extract(a.value, '$.key') AS option_key, "
            "json_extract(a.value, '$.label') AS option_label "
            "FROM base AS b JOIN json_each(b.author_pairs_json) AS a "
            "UNION ALL SELECT b.item_pk, b.title_id, b.crew_score, b.facet_loan_count, "
            "'__missing__' AS option_key, NULL AS option_label FROM base AS b "
            "WHERE json_array_length(b.author_pairs_json)=0)"
        )
    else:
        if field == "publication_year":
            option_expression = "CAST(b.publication_year AS TEXT)"
        elif field == "acquisition_year":
            option_expression = "NULLIF(substr(b.acquisition_date, 1, 4), '')"
        elif field == "crew_score":
            option_expression = "CAST(b.crew_score AS TEXT)"
            label_expression = option_expression
        else:
            key_column, label_column = {
                "shelf": ("shelf_key", "shelf"),
                "medium_type": ("medium_type_key", "medium_type"),
                "level": ("level_key", "level"),
                "target_audience": ("target_audience_key", "target_audience"),
                "collection": ("collection_key", "collection"),
                "language": ("language_key", "language"),
                "condition": ("condition", "condition"),
            }[field]
            option_expression = f"NULLIF(b.{key_column}, '')"
            label_expression = f"b.{label_column}"
        if field in {"publication_year", "acquisition_year"}:
            label_expression = option_expression
        source_cte = (
            "facet_source AS MATERIALIZED (SELECT b.item_pk, b.title_id, b.crew_score, "
            "b.facet_loan_count, "
            f"COALESCE({option_expression}, '{MISSING_KEY}') AS option_key, "
            f"{label_expression} AS option_label FROM base AS b)"
        )

    grouped_cte = (
        "facet_groups AS (SELECT option_key, option_label, "
        "COUNT(DISTINCT item_pk) AS copy_count, "
        "COUNT(DISTINCT title_id) AS title_count, SUM(facet_loan_count) AS loan_count, "
        "SUM(CASE WHEN facet_loan_count=0 THEN 1 ELSE 0 END) AS inactive_count, "
        "AVG(crew_score) AS average_crew_score FROM facet_source "
        "GROUP BY option_key, option_label)"
    )
    ctes = [*period_ctes, base_cte, totals_cte]
    ctes.extend(part for part in (age_cte, source_cte, grouped_cte) if part)
    grouped_sql = (
        "WITH "
        + ", ".join(ctes)
        + " SELECT g.option_key, g.option_label, g.copy_count, g.title_count, g.loan_count, "
        "g.inactive_count, g.average_crew_score, t.scope_copy_count, t.scope_title_count, "
        "t.scope_loan_count, t.scope_inactive_count FROM facet_groups AS g "
        "CROSS JOIN scope_totals AS t"
    )
    with usage_analytics_connection(db) as connection:
        if connection is None:
            raise RuntimeError("The published usage analytics database is unavailable")
        result = (
            connection.exec_driver_sql(
                grouped_sql, (*period_cte_params, *where_params, *age_params)
            )
            .mappings()
            .all()
        )

    for row in result:
        key = str(row["option_key"])
        label = row["option_label"] or ""
        if needle and needle not in normalize_search_text(label):
            continue
        entry = found.setdefault(
            key,
            {
                "key": key,
                "label": label or None,
                "copy_count": 0,
                "title_count": 0,
                "loan_count": 0,
                "inactive_count": 0,
                "crew_score_total": 0.0,
                "crew_score_count": 0,
                "scope_copy_count": row["scope_copy_count"] or 0,
                "scope_title_count": row["scope_title_count"] or 0,
                "scope_loan_count": row["scope_loan_count"] or 0,
                "scope_inactive_count": row["scope_inactive_count"] or 0,
            },
        )
        copies = int(row["copy_count"] or 0)
        entry["copy_count"] += copies
        entry["title_count"] += int(row["title_count"] or 0)
        entry["loan_count"] += int(row["loan_count"] or 0)
        entry["inactive_count"] += int(row["inactive_count"] or 0)
        if row["average_crew_score"] is not None:
            entry["crew_score_total"] += float(row["average_crew_score"]) * copies
            entry["crew_score_count"] += copies

    options = []
    for entry in found.values():
        copies = entry["copy_count"]
        titles = entry["title_count"]
        loans = entry["loan_count"]
        scope_copies = entry["scope_copy_count"]
        scope_loans = entry["scope_loan_count"]
        if facet_metric == "copy_count":
            facet_value = float(copies)
        elif facet_metric == "title_count":
            facet_value = float(titles)
        elif facet_metric in {"loan_count", "previous_loan_count", "loan_change"}:
            facet_value = float(loans)
        elif facet_metric == "rotation":
            facet_value = loans / copies if copies else None
        elif facet_metric == "loan_share":
            facet_value = loans / scope_loans if scope_loans else None
        elif facet_metric == "holdings_share":
            facet_value = copies / scope_copies if scope_copies else None
        elif facet_metric == "inactive_proportion":
            facet_value = entry["inactive_count"] / copies if copies else None
        else:
            facet_value = (
                entry["crew_score_total"] / entry["crew_score_count"]
                if entry["crew_score_count"]
                else None
            )
        options.append(
            {
                "key": entry["key"],
                "label": entry["label"],
                "copy_count": copies,
                "facet_value": facet_value,
            }
        )
    if sort_by_metric:
        options.sort(
            key=lambda option: (
                option["facet_value"] is None,
                -(option["facet_value"] or 0),
                option["label"] is None,
                normalize_label(option["label"]),
            )
        )
    elif field in {"publication_year", "acquisition_year", "crew_score", "reader_age"}:
        options.sort(
            key=lambda option: (
                option["label"] is None,
                int(option["label"]) if option["label"] is not None else 0,
            )
        )
    else:
        options.sort(key=lambda option: (option["label"] is None, normalize_label(option["label"])))
    total = len(options)
    return {
        "field": field,
        "options": options[offset : offset + limit],
        "total": total,
        "limit": limit,
        "offset": offset,
        "source": "snapshot",
    }
