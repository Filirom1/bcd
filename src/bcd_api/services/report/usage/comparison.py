"""Comparison orchestration and result merging for Usage reports."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..periods import previous_year_window, resolve_report_period
from ._common import GROUP_FIELDS, normalize_label
from .report import get_usage_report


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
    barcodes: list[str] | None = None,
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
        "language": language,
        "condition": condition,
        "search": search,
        "barcodes": barcodes,
        "reader_age": reader_age,
    }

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
                "loan_change": previous_values["loan_count"] - current_values["loan_count"],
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
                return group["previous"]["loan_count"] - group["current"]["loan_count"]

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
            field: change(current_metric[field], previous_metric[field]) for field in current_metric
        },
        "groups": paged_grid_groups,
        "group_by": group_by,
        "sort_by": sort_by,
        "pagination": grid_pagination,
        "attribution": current_report["attribution"],
        "warnings": warnings,
    }
