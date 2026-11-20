"""Usage API endpoints, including explicit snapshot refresh and CSV exports."""

import csv
import logging
import tempfile
from datetime import date
from numbers import Number
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ....core.deps import get_db
from ....schemas.report_usage import (
    UsageComparisonExportRequest,
    UsageComparisonResponse,
    UsageExportRequest,
    UsageFacetResponse,
    UsageReportResponse,
    UsageSnapshotStatus,
)
from ....services import report as report_service

logger = logging.getLogger(__name__)
router = APIRouter()

REPORT_PERIOD_PATTERN = (
    "^(school_year_to_date|calendar_year_to_date|last_7_days|last_30_days|"
    "last_365_days|last_730_days|all|custom)$"
)


def _require_usage_snapshot(db: Session) -> dict:
    status = report_service.get_usage_snapshot_status(db)
    if not status["available"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "analytics_refresh_required",
                "message": "Actualisez les analyses avant de consulter les rapports.",
                "snapshot": status,
            },
        )
    return status


def _safe_csv_cell(value):
    if isinstance(value, Number) and not isinstance(value, bool) and value < 0:
        return value
    text = "" if value is None else str(value)
    text = text.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    return f"'{text}" if text.lstrip().startswith(("=", "+", "-", "@")) else text


@router.post("/usage/refresh", response_model=UsageSnapshotStatus)
def refresh_usage_snapshot(db: Session = Depends(get_db)):
    """Explicitly rebuild the durable analytics read model from SQLite."""
    result = report_service.refresh_usage_snapshot(db)
    if result["state"] == "error":
        raise HTTPException(
            status_code=503,
            detail="The analytics database could not be refreshed; any previous generation was retained.",
        )
    return result


@router.get("/usage", response_model=UsageReportResponse)
def get_usage_report(
    group_by: str = Query(
        "title", pattern="^(item|title|shelf|medium_type|level|target_audience|author|collection)$"
    ),
    report_period: str = Query("school_year_to_date", pattern=REPORT_PERIOD_PATTERN),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    shelf: list[str] = Query(default=[]),
    medium_type: list[str] = Query(default=[]),
    level: list[str] = Query(default=[]),
    target_audience: list[str] = Query(default=[]),
    author: list[str] = Query(default=[]),
    collection: list[str] = Query(default=[]),
    publication_year_min: Optional[int] = Query(None, ge=0, le=9999),
    publication_year_max: Optional[int] = Query(None, ge=0, le=9999),
    copy_count_min: Optional[float] = Query(None, ge=0),
    copy_count_max: Optional[float] = Query(None, ge=0),
    loan_count_min: Optional[float] = Query(None, ge=0),
    loan_count_max: Optional[float] = Query(None, ge=0),
    loan_count_730d_min: Optional[float] = Query(None, ge=0),
    loan_count_730d_max: Optional[float] = Query(None, ge=0),
    loan_count_all_min: Optional[float] = Query(None, ge=0),
    loan_count_all_max: Optional[float] = Query(None, ge=0),
    rotation_730d_min: Optional[float] = Query(None, ge=0, le=10000),
    rotation_730d_max: Optional[float] = Query(None, ge=0, le=10000),
    rotation_min: Optional[float] = Query(None, ge=0, le=10000),
    rotation_max: Optional[float] = Query(None, ge=0, le=10000),
    loan_share_min: Optional[float] = Query(None, ge=0, le=1),
    loan_share_max: Optional[float] = Query(None, ge=0, le=1),
    holdings_share_min: Optional[float] = Query(None, ge=0, le=1),
    holdings_share_max: Optional[float] = Query(None, ge=0, le=1),
    inactive_proportion_min: Optional[float] = Query(None, ge=0, le=1),
    inactive_proportion_max: Optional[float] = Query(None, ge=0, le=1),
    crew_score_min: Optional[int] = Query(None, ge=0, le=9),
    crew_score_max: Optional[int] = Query(None, ge=0, le=9),
    acquired_from: Optional[date] = Query(None),
    acquired_to: Optional[date] = Query(None),
    include_missing_publication_year: bool = Query(False),
    include_missing_acquisition_date: bool = Query(False),
    only_missing_last_inventoried_at: bool = Query(False),
    language: Optional[str] = Query(None, max_length=11),
    condition: Optional[str] = Query(None, pattern="^(good|damaged)$"),
    reader_age: list[int] = Query(default=[]),
    search: Optional[str] = Query(None, max_length=200),
    barcodes: list[str] = Query(default=[], max_length=10000),
    sort_by: str = Query(
        "rotation",
        pattern="^(loans|rotation|copies|titles|loan_share|holdings_share|inactive_proportion|crew_score|label)$",
    ),
    direction: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    include_total: bool = Query(True),
    db: Session = Depends(get_db),
):
    """Grouped usage for a selected subset of the current loanable collection."""
    snapshot_status = _require_usage_snapshot(db)
    try:
        return report_service.get_usage_report(
            db,
            _snapshot_status=snapshot_status,
            group_by=group_by,
            report_period=report_period,
            start_date=start_date,
            end_date=end_date,
            shelf=shelf,
            medium_type=medium_type,
            level=level,
            target_audience=target_audience,
            author=author,
            collection=collection,
            publication_year_min=publication_year_min,
            publication_year_max=publication_year_max,
            copy_count_min=copy_count_min,
            copy_count_max=copy_count_max,
            loan_count_min=loan_count_min,
            loan_count_max=loan_count_max,
            loan_count_730d_min=loan_count_730d_min,
            loan_count_730d_max=loan_count_730d_max,
            loan_count_all_min=loan_count_all_min,
            loan_count_all_max=loan_count_all_max,
            rotation_730d_min=rotation_730d_min,
            rotation_730d_max=rotation_730d_max,
            rotation_min=rotation_min,
            rotation_max=rotation_max,
            loan_share_min=loan_share_min,
            loan_share_max=loan_share_max,
            holdings_share_min=holdings_share_min,
            holdings_share_max=holdings_share_max,
            inactive_proportion_min=inactive_proportion_min,
            inactive_proportion_max=inactive_proportion_max,
            crew_score_min=crew_score_min,
            crew_score_max=crew_score_max,
            acquired_from=acquired_from,
            acquired_to=acquired_to,
            include_missing_publication_year=include_missing_publication_year,
            include_missing_acquisition_date=include_missing_acquisition_date,
            only_missing_last_inventoried_at=only_missing_last_inventoried_at,
            language=language,
            condition=condition,
            reader_age=reader_age,
            search=search,
            barcodes=barcodes,
            sort_by=sort_by,
            direction=direction,
            limit=limit,
            offset=offset,
            include_total=include_total,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/usage/comparison", response_model=UsageComparisonResponse)
def get_usage_comparison(
    group_by: str = Query(
        "medium_type",
        pattern="^(item|title|shelf|medium_type|level|target_audience|author|collection)$",
    ),
    sort_by: str = Query(
        "label",
        pattern="^(loans|previous_loans|loan_change|rotation|copies|titles|label)$",
    ),
    direction: str = Query("asc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    copy_count_min: Optional[float] = Query(None, ge=0),
    copy_count_max: Optional[float] = Query(None, ge=0),
    loan_count_730d_min: Optional[float] = Query(None, ge=0),
    loan_count_730d_max: Optional[float] = Query(None, ge=0),
    loan_count_all_min: Optional[float] = Query(None, ge=0),
    loan_count_all_max: Optional[float] = Query(None, ge=0),
    rotation_730d_min: Optional[float] = Query(None, ge=0, le=10000),
    rotation_730d_max: Optional[float] = Query(None, ge=0, le=10000),
    only_missing_last_inventoried_at: bool = Query(False),
    shelf: list[str] = Query(default=[]),
    medium_type: list[str] = Query(default=[]),
    level: list[str] = Query(default=[]),
    target_audience: list[str] = Query(default=[]),
    author: list[str] = Query(default=[]),
    collection: list[str] = Query(default=[]),
    publication_year_min: Optional[int] = Query(None, ge=0, le=9999),
    publication_year_max: Optional[int] = Query(None, ge=0, le=9999),
    crew_score_min: Optional[int] = Query(None, ge=0, le=9),
    crew_score_max: Optional[int] = Query(None, ge=0, le=9),
    acquired_from: Optional[date] = Query(None),
    acquired_to: Optional[date] = Query(None),
    include_missing_publication_year: bool = Query(False),
    include_missing_acquisition_date: bool = Query(False),
    language: Optional[str] = Query(None, max_length=11),
    condition: Optional[str] = Query(None, pattern="^(good|damaged)$"),
    reader_age: list[int] = Query(default=[]),
    search: Optional[str] = Query(None, max_length=200),
    barcodes: list[str] = Query(default=[], max_length=10000),
    report_period: Optional[str] = Query(None, pattern=REPORT_PERIOD_PATTERN),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    comparison_mode: Optional[str] = Query(None, pattern="^(same_period_last_year|custom)$"),
    current_start_date: Optional[date] = Query(None),
    current_end_date: Optional[date] = Query(None),
    previous_start_date: Optional[date] = Query(None),
    previous_end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    """Compare two usage periods, defaulting to matching school-year dates."""
    snapshot_status = _require_usage_snapshot(db)
    try:
        return report_service.get_usage_comparison(
            db,
            _snapshot_status=snapshot_status,
            group_by=group_by,
            sort_by=sort_by,
            direction=direction,
            limit=limit,
            offset=offset,
            copy_count_min=copy_count_min,
            copy_count_max=copy_count_max,
            loan_count_730d_min=loan_count_730d_min,
            loan_count_730d_max=loan_count_730d_max,
            loan_count_all_min=loan_count_all_min,
            loan_count_all_max=loan_count_all_max,
            rotation_730d_min=rotation_730d_min,
            rotation_730d_max=rotation_730d_max,
            only_missing_last_inventoried_at=only_missing_last_inventoried_at,
            shelf=shelf,
            medium_type=medium_type,
            level=level,
            target_audience=target_audience,
            author=author,
            collection=collection,
            publication_year_min=publication_year_min,
            publication_year_max=publication_year_max,
            crew_score_min=crew_score_min,
            crew_score_max=crew_score_max,
            acquired_from=acquired_from,
            acquired_to=acquired_to,
            include_missing_publication_year=include_missing_publication_year,
            include_missing_acquisition_date=include_missing_acquisition_date,
            language=language,
            condition=condition,
            reader_age=reader_age,
            search=search,
            barcodes=barcodes,
            report_period=report_period,
            start_date=start_date,
            end_date=end_date,
            comparison_mode=comparison_mode,
            current_start_date=current_start_date,
            current_end_date=current_end_date,
            previous_start_date=previous_start_date,
            previous_end_date=previous_end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/usage/export")
def export_usage_report_csv(
    request: UsageExportRequest,
    db: Session = Depends(get_db),
):
    """Generate the complete filtered usage CSV on the server."""
    export_path: Path | None = None

    def remove_export_file(path: Path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove temporary usage CSV %s", path)

    try:
        snapshot_status = _require_usage_snapshot(db)
        params = request.model_dump(exclude={"metadata", "headers", "columns"})
        result = report_service.get_usage_report(
            db, **params, limit=None, offset=0, _snapshot_status=snapshot_status
        )
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            suffix=".csv",
            delete=False,
        ) as output:
            export_path = Path(output.name)
            writer = csv.writer(output)

            for label, value in request.metadata:
                writer.writerow((_safe_csv_cell(label), _safe_csv_cell(value)))
            writer.writerow(tuple(_safe_csv_cell(header) for header in request.headers))
            keys = request.columns or (
                "label",
                "title_count",
                "copy_count",
                "loan_count",
                "rotation",
                "loan_share",
                "holdings_share",
                "inactive_copy_count",
            )
            if len(keys) != len(request.headers):
                raise ValueError("The number of CSV headers must match the selected columns")
            for group in result["groups"]:
                writer.writerow(_safe_csv_cell(group.get(key)) for key in keys)
    except ValueError as exc:
        if export_path is not None:
            remove_export_file(export_path)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (SQLAlchemyError, OSError, csv.Error) as exc:
        if export_path is not None:
            remove_export_file(export_path)
        logger.exception("Could not generate the complete usage CSV")
        raise HTTPException(status_code=500, detail="Could not generate the usage CSV") from exc

    return FileResponse(
        export_path,
        media_type="text/csv",
        filename="collection-usage.csv",
        background=BackgroundTask(remove_export_file, export_path),
    )


@router.post("/usage/comparison/export")
def export_usage_comparison_csv(
    request: UsageComparisonExportRequest,
    db: Session = Depends(get_db),
):
    """Generate a complete CSV for the aligned A/B comparison groups."""
    export_path: Path | None = None

    def remove_export_file(path: Path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove temporary usage comparison CSV %s", path)

    try:
        snapshot_status = _require_usage_snapshot(db)
        params = request.model_dump(exclude={"metadata", "headers", "columns"})
        keys = request.columns or (
            "rank",
            "label",
            "title_count",
            "copy_count",
            "current",
            "previous",
            "loan_change",
        )
        if len(keys) != len(request.headers):
            raise ValueError("The number of CSV headers must match the selected columns")
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            suffix=".csv",
            delete=False,
        ) as output:
            export_path = Path(output.name)
            writer = csv.writer(output)

            for label, value in request.metadata:
                writer.writerow((_safe_csv_cell(label), _safe_csv_cell(value)))
            writer.writerow(tuple(_safe_csv_cell(header) for header in request.headers))

            result = report_service.get_usage_comparison(
                db, **params, limit=None, offset=0, _snapshot_status=snapshot_status
            )
            for group in result["groups"]:
                values = {
                    "rank": group["rank"],
                    "label": group["label"],
                    "title": group.get("title"),
                    "title_count": group["current"]["title_count"],
                    "copy_count": group["current"]["copy_count"],
                    "current": group["current"]["loan_count"],
                    "previous": group["previous"]["loan_count"],
                    "loan_change": group["loan_change"],
                }
                for metric_key in (
                    "title_count",
                    "copy_count",
                    "loan_count",
                    "rotation",
                    "loan_share",
                    "holdings_share",
                    "inactive_proportion",
                    "crew_score",
                ):
                    current_value = group["current"].get(metric_key)
                    previous_value = group["previous"].get(metric_key)
                    difference = (
                        previous_value - current_value
                        if current_value is not None and previous_value is not None
                        else None
                    )
                    values[metric_key] = (
                        f"A: {current_value if current_value is not None else '—'}; "
                        f"B: {previous_value if previous_value is not None else '—'}; "
                        f"B − A: {difference if difference is not None else '—'}"
                    )
                writer.writerow(_safe_csv_cell(values[key]) for key in keys)
    except ValueError as exc:
        if export_path is not None:
            remove_export_file(export_path)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        if export_path is not None:
            remove_export_file(export_path)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (SQLAlchemyError, OSError, csv.Error) as exc:
        if export_path is not None:
            remove_export_file(export_path)
        logger.exception("Could not generate the complete usage comparison CSV")
        raise HTTPException(
            status_code=500, detail="Could not generate the usage comparison CSV"
        ) from exc

    return FileResponse(
        export_path,
        media_type="text/csv",
        filename="collection-usage-comparison.csv",
        background=BackgroundTask(remove_export_file, export_path),
    )


@router.get("/usage-facets/{field}", response_model=UsageFacetResponse)
def get_usage_facet_options(
    field: str,
    search: str = Query("", max_length=100),
    report_search: Optional[str] = Query(None, max_length=200),
    report_period: str = Query("all", pattern=REPORT_PERIOD_PATTERN),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    group_by: str = Query(
        "title", pattern="^(item|title|shelf|medium_type|level|target_audience|author|collection)$"
    ),
    facet_metric: str = Query(
        "copy_count",
        pattern="^(copy_count|title_count|loan_count|previous_loan_count|loan_change|rotation|loan_share|holdings_share|inactive_proportion|crew_score)$",
    ),
    sort_by_metric: bool = Query(False),
    previous_start_date: Optional[date] = Query(None),
    previous_end_date: Optional[date] = Query(None),
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    shelf: list[str] = Query(default=[]),
    medium_type: list[str] = Query(default=[]),
    level: list[str] = Query(default=[]),
    target_audience: list[str] = Query(default=[]),
    author: list[str] = Query(default=[]),
    collection: list[str] = Query(default=[]),
    publication_year_min: Optional[int] = Query(None, ge=0, le=9999),
    publication_year_max: Optional[int] = Query(None, ge=0, le=9999),
    crew_score_min: Optional[int] = Query(None, ge=0, le=9),
    crew_score_max: Optional[int] = Query(None, ge=0, le=9),
    acquired_from: Optional[date] = Query(None),
    acquired_to: Optional[date] = Query(None),
    include_missing_publication_year: bool = Query(False),
    include_missing_acquisition_date: bool = Query(False),
    only_missing_last_inventoried_at: bool = Query(False),
    language: Optional[str] = Query(None, max_length=11),
    condition: Optional[str] = Query(None, pattern="^(good|damaged)$"),
    reader_age: list[int] = Query(default=[]),
    barcodes: list[str] = Query(default=[], max_length=10000),
    db: Session = Depends(get_db),
):
    """Return bounded filter values for a collection dimension."""
    snapshot_status = _require_usage_snapshot(db)
    try:
        return report_service.get_usage_facet_options(
            db,
            field,
            _snapshot_status=snapshot_status,
            search=search,
            report_search=report_search,
            report_period=report_period,
            start_date=start_date,
            end_date=end_date,
            group_by=group_by,
            facet_metric=facet_metric,
            sort_by_metric=sort_by_metric,
            previous_start_date=previous_start_date,
            previous_end_date=previous_end_date,
            limit=limit,
            offset=offset,
            shelf=shelf,
            medium_type=medium_type,
            level=level,
            target_audience=target_audience,
            author=author,
            collection=collection,
            publication_year_min=publication_year_min,
            publication_year_max=publication_year_max,
            crew_score_min=crew_score_min,
            crew_score_max=crew_score_max,
            acquired_from=acquired_from,
            acquired_to=acquired_to,
            include_missing_publication_year=include_missing_publication_year,
            include_missing_acquisition_date=include_missing_acquisition_date,
            only_missing_last_inventoried_at=only_missing_last_inventoried_at,
            language=language,
            condition=condition,
            reader_age=reader_age,
            barcodes=barcodes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
