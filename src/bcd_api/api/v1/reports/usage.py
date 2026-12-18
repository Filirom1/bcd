"""Usage API endpoints, including explicit snapshot refresh and CSV exports."""

import csv
import logging
import tempfile
from datetime import date
from numbers import Number
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ....core.deps import get_db
from ....models.system_settings import SystemSettings
from ....schemas.report_usage import (
    UsageComparisonExportRequest,
    UsageComparisonQuery,
    UsageComparisonResponse,
    UsageCqlCompileQuery,
    UsageExportRequest,
    UsageFacetQuery,
    UsageFacetResponse,
    UsageReportQuery,
    UsageReportResponse,
    UsageSnapshotStatus,
)
from ....services import report as report_service
from ....services.catalog._validation import item_barcode_prefixes
from ....services.report.usage.cql import compile_hybrid_usage_cql, usage_cql_schema

logger = logging.getLogger(__name__)
router = APIRouter()

REPORT_PERIOD_PATTERN = (
    "^(school_year_to_date|calendar_year_to_date|last_7_days|last_30_days|"
    "last_365_days|last_730_days|all|custom)$"
)
COMPARISON_CQL_FILTERS = frozenset(
    {
        "copy_count_min",
        "copy_count_max",
        "loan_count_730d_min",
        "loan_count_730d_max",
        "loan_count_all_min",
        "loan_count_all_max",
        "rotation_730d_min",
        "rotation_730d_max",
        "only_missing_last_inventoried_at",
        "shelf",
        "medium_type",
        "level",
        "target_audience",
        "author",
        "collection",
        "publication_year_min",
        "publication_year_max",
        "crew_score_min",
        "crew_score_max",
        "acquired_from",
        "acquired_to",
        "include_missing_publication_year",
        "include_missing_acquisition_date",
        "only_present_publication_year",
        "only_present_acquisition_date",
        "only_present_last_inventoried_at",
        "publication_year_not_equal",
        "acquired_not_equal",
        "crew_score_not_equal",
        "reader_age_not_equal",
        "barcode_exclusions",
        "language",
        "condition",
        "reader_age",
        "search",
        "search_any",
        "search_any_groups",
        "search_fields_any",
        "search_fields_any_groups",
        "search_fields_all",
        "search_field_conditions",
        "search_fields_equal",
        "search_fields_exact",
        "search_fields_none",
        "search_fields_exact_none",
        "exclude_filters",
        "title_search",
        "barcode_constraints",
        "scope_barcodes",
    }
)
_USAGE_QUERY_FIELDS = {
    "get_usage_report": set(UsageReportQuery.model_fields),
    "get_usage_comparison": set(UsageComparisonQuery.model_fields),
    "get_usage_facet_options": set(UsageFacetQuery.model_fields),
}


def _reject_unsupported_usage_query_parameters(request: Request) -> None:
    route = request.scope.get("route")
    allowed = _USAGE_QUERY_FIELDS.get(getattr(route, "name", ""))
    if allowed is None:
        return
    unknown = sorted(set(request.query_params.keys()) - allowed)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "unsupported_usage_query_parameter",
                "message": "Usage filters must be expressed with the cql parameter.",
                "parameters": unknown,
            },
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


def _compile_usage_cql(
    db: Session, source: str | None, *, include_ui_metadata: bool = False
) -> dict:
    """Compile a usage query using configured barcode prefix and language."""
    setting = db.query(
        SystemSettings.item_barcode_prefix,
        SystemSettings.language,
        SystemSettings.id_validation_regex,
    ).first()
    prefix = setting[0] if setting else "."
    language = setting[1] if setting else "fr"
    return compile_hybrid_usage_cql(
        source,
        item_barcode_prefix=prefix,
        language=language,
        item_id_validation_regex=setting[2] if setting else r"^\d+$",
        include_ui_metadata=include_ui_metadata,
    )


@router.get("/usage/cql/schema")
def get_usage_cql_schema(db: Session = Depends(get_db)):
    """Return the active CQL indexes, relations, and localized aliases."""
    setting = db.query(
        SystemSettings.item_barcode_prefix,
        SystemSettings.language,
    ).first()
    schema = usage_cql_schema(setting[1] if setting else "fr")
    schema["barcodePrefixes"] = list(item_barcode_prefixes(setting[0] if setting else "."))
    return schema


@router.post("/usage/cql/compile")
def compile_usage_cql_query(request: UsageCqlCompileQuery, db: Session = Depends(get_db)):
    """Translate hybrid search input and return the usage-context filters."""
    try:
        return _compile_usage_cql(db, request.cql, include_ui_metadata=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _merge_barcode_scope(filters: dict, scope_barcodes: list[str] | None) -> dict:
    if scope_barcodes:
        filters["scope_barcodes"] = list(
            dict.fromkeys(
                [
                    *filters.get("scope_barcodes", []),
                    *(value.strip() for value in scope_barcodes if value.strip()),
                ]
            )
        )
    return filters


def _resolve_cql_sort(filters: dict, sort_by: str, direction: str) -> tuple[str, str]:
    return (
        filters.pop("_cql_sort_by", None) or sort_by,
        filters.pop("_cql_direction", None) or direction,
    )


_FACET_FILTER_FIELDS = {
    "shelf": ({"shelf"}, "shelf"),
    "medium_type": ({"medium_type"}, "type"),
    "level": ({"level"}, "level"),
    "target_audience": ({"target_audience"}, "target_audience"),
    "author": ({"author"}, "creator"),
    "collection": ({"collection"}, "collection"),
    "language": ({"language"}, "language"),
    "condition": ({"condition"}, "condition"),
    "reader_age": ({"reader_age"}, "reader_age"),
    "publication_year": (
        {
            "publication_year_min",
            "publication_year_max",
            "include_missing_publication_year",
            "only_present_publication_year",
            "publication_year_not_equal",
        },
        None,
    ),
    "acquisition_year": (
        {
            "acquired_from",
            "acquired_to",
            "include_missing_acquisition_date",
            "only_present_acquisition_date",
            "acquired_not_equal",
        },
        None,
    ),
    "last_inventory": (
        {"only_missing_last_inventoried_at", "only_present_last_inventoried_at"},
        None,
    ),
}
_SEARCH_FIELD_RELATIONS = (
    "search_fields_any",
    "search_fields_all",
    "search_fields_equal",
    "search_fields_exact",
)


def _omit_usage_facet_filter(filters: dict, facet: str) -> dict:
    """Keep a facet's own CQL constraints from restricting its option counts."""
    excluded_filters, search_key = _FACET_FILTER_FIELDS.get(facet, (set(), None))
    result = {key: value for key, value in filters.items() if key not in excluded_filters}
    if search_key is not None:
        for relation in _SEARCH_FIELD_RELATIONS:
            values = result.get(relation)
            if values is not None:
                values = {key: value for key, value in values.items() if key != search_key}
                if values:
                    result[relation] = values
                else:
                    result.pop(relation, None)
        if "search_fields_any_groups" in result:
            groups = [
                {key: value for key, value in group.items() if key != search_key}
                for group in result["search_fields_any_groups"]
            ]
            result["search_fields_any_groups"] = [group for group in groups if group]
            if not result["search_fields_any_groups"]:
                result.pop("search_fields_any_groups")
    omitted_condition_fields = {search_key} if search_key is not None else set()
    if facet == "publication_year":
        omitted_condition_fields.add("publication_year")
    if "search_field_conditions" in result and omitted_condition_fields:
        result["search_field_conditions"] = [
            condition
            for condition in result["search_field_conditions"]
            if condition.get("field") not in omitted_condition_fields
        ]
        if not result["search_field_conditions"]:
            result.pop("search_field_conditions")
    return result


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


@router.get(
    "/usage",
    response_model=UsageReportResponse,
    dependencies=[Depends(_reject_unsupported_usage_query_parameters)],
)
def get_usage_report(
    cql: Optional[str] = Query(None, max_length=4000),
    scope_barcodes: list[str] | None = Query(None, max_length=10000),
    group_by: str = Query(
        "title", pattern="^(item|title|shelf|medium_type|level|target_audience|author|collection)$"
    ),
    report_period: str = Query("school_year_to_date", pattern=REPORT_PERIOD_PATTERN),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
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
        filter_kwargs = _merge_barcode_scope(_compile_usage_cql(db, cql), scope_barcodes)
        sort_by, direction = _resolve_cql_sort(filter_kwargs, sort_by, direction)
        return report_service.get_usage_report(
            db,
            _snapshot_status=snapshot_status,
            group_by=group_by,
            report_period=report_period,
            start_date=start_date,
            end_date=end_date,
            **filter_kwargs,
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


@router.post("/usage/query", response_model=UsageReportResponse)
def post_usage_report_query(request: UsageReportQuery, db: Session = Depends(get_db)):
    """Run a usage query with large selection scopes in the request body."""
    return get_usage_report(
        cql=request.cql,
        scope_barcodes=request.scope_barcodes,
        group_by=request.group_by,
        report_period=request.report_period,
        start_date=request.start_date,
        end_date=request.end_date,
        sort_by=request.sort_by,
        direction=request.direction,
        limit=request.limit,
        offset=request.offset,
        include_total=request.include_total,
        db=db,
    )


@router.get(
    "/usage/comparison",
    response_model=UsageComparisonResponse,
    dependencies=[Depends(_reject_unsupported_usage_query_parameters)],
)
def get_usage_comparison(
    cql: Optional[str] = Query(None, max_length=4000),
    scope_barcodes: list[str] | None = Query(None, max_length=10000),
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
    report_period: Optional[str] = Query(None, pattern=REPORT_PERIOD_PATTERN),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    comparison_mode: Optional[str] = Query(None, pattern="^(same_period_last_year|custom)$"),
    previous_start_date: Optional[date] = Query(None),
    previous_end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    """Compare two usage periods, defaulting to matching school-year dates."""
    snapshot_status = _require_usage_snapshot(db)
    try:
        comparison_filter_kwargs = _merge_barcode_scope(_compile_usage_cql(db, cql), scope_barcodes)
        sort_by, direction = _resolve_cql_sort(comparison_filter_kwargs, sort_by, direction)
        unsupported = set(comparison_filter_kwargs) - COMPARISON_CQL_FILTERS
        if unsupported:
            raise ValueError("These CQL usage metrics cannot filter period comparisons")
        return report_service.get_usage_comparison(
            db,
            _snapshot_status=snapshot_status,
            group_by=group_by,
            sort_by=sort_by,
            direction=direction,
            limit=limit,
            offset=offset,
            **comparison_filter_kwargs,
            report_period=report_period,
            start_date=start_date,
            end_date=end_date,
            comparison_mode=comparison_mode,
            previous_start_date=previous_start_date,
            previous_end_date=previous_end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/usage/comparison/query", response_model=UsageComparisonResponse)
def post_usage_comparison_query(request: UsageComparisonQuery, db: Session = Depends(get_db)):
    """Run a usage comparison with large selection scopes in the request body."""
    return get_usage_comparison(
        cql=request.cql,
        scope_barcodes=request.scope_barcodes,
        group_by=request.group_by,
        sort_by=request.sort_by,
        direction=request.direction,
        limit=request.limit,
        offset=request.offset,
        report_period=request.report_period,
        start_date=request.start_date,
        end_date=request.end_date,
        comparison_mode=request.comparison_mode,
        previous_start_date=request.previous_start_date,
        previous_end_date=request.previous_end_date,
        db=db,
    )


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
        params = request.model_dump(exclude={"metadata", "headers", "columns", "cql"})
        params = _merge_barcode_scope(params, params.pop("scope_barcodes", None))
        if request.cql is not None:
            params.update(
                _merge_barcode_scope(
                    _compile_usage_cql(db, request.cql), params.get("scope_barcodes")
                )
            )
        params["sort_by"], params["direction"] = _resolve_cql_sort(
            params, params["sort_by"], params["direction"]
        )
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
        params = request.model_dump(exclude={"metadata", "headers", "columns", "cql"})
        params = _merge_barcode_scope(params, params.pop("scope_barcodes", None))
        if request.cql is not None:
            compiled = _merge_barcode_scope(
                _compile_usage_cql(db, request.cql), params.get("scope_barcodes")
            )
            params["sort_by"], params["direction"] = _resolve_cql_sort(
                compiled, params["sort_by"], params["direction"]
            )
            unsupported = set(compiled) - COMPARISON_CQL_FILTERS
            if unsupported:
                raise ValueError("These CQL usage metrics cannot filter period comparisons")
            params.update(compiled)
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


@router.get(
    "/usage-facets/{field}",
    response_model=UsageFacetResponse,
    dependencies=[Depends(_reject_unsupported_usage_query_parameters)],
)
def get_usage_facet_options(
    field: str,
    cql: Optional[str] = Query(None, max_length=4000),
    scope_barcodes: list[str] | None = Query(None, max_length=10000),
    search: str = Query("", max_length=100),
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
    db: Session = Depends(get_db),
):
    """Return bounded filter values for a collection dimension."""
    snapshot_status = _require_usage_snapshot(db)
    try:
        filter_kwargs = _merge_barcode_scope(_compile_usage_cql(db, cql), scope_barcodes)
        filter_kwargs.pop("_cql_sort_by", None)
        filter_kwargs.pop("_cql_direction", None)
        filter_kwargs = _omit_usage_facet_filter(filter_kwargs, field)
        # Facet options are computed over item facts. Group-level usage metrics
        # such as rotation and loan shares are not facet predicates here.
        facet_filter_keys = {
            "shelf",
            "medium_type",
            "level",
            "target_audience",
            "author",
            "collection",
            "publication_year_min",
            "publication_year_max",
            "crew_score_min",
            "crew_score_max",
            "acquired_from",
            "acquired_to",
            "include_missing_publication_year",
            "include_missing_acquisition_date",
            "only_missing_last_inventoried_at",
            "language",
            "only_present_publication_year",
            "only_present_acquisition_date",
            "only_present_last_inventoried_at",
            "publication_year_not_equal",
            "acquired_not_equal",
            "crew_score_not_equal",
            "reader_age_not_equal",
            "barcode_exclusions",
            "condition",
            "reader_age",
            "barcode_constraints",
            "scope_barcodes",
            "search",
            "search_any",
            "search_any_groups",
            "exclude_filters",
            "title_search",
            "search_fields_any",
            "search_fields_any_groups",
            "search_fields_all",
            "search_field_conditions",
            "search_fields_equal",
            "search_fields_exact",
            "search_fields_none",
            "search_fields_exact_none",
        }
        filter_kwargs = {
            key: value for key, value in filter_kwargs.items() if key in facet_filter_keys
        }
        if "search" in filter_kwargs:
            filter_kwargs["report_search"] = filter_kwargs.pop("search")
        if "search_any" in filter_kwargs:
            filter_kwargs["report_search_any"] = filter_kwargs.pop("search_any")
        if "search_any_groups" in filter_kwargs:
            filter_kwargs["report_search_any_groups"] = filter_kwargs.pop("search_any_groups")
        return report_service.get_usage_facet_options(
            db,
            field,
            _snapshot_status=snapshot_status,
            search=search,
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
            **filter_kwargs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/usage-facets/{field}/query", response_model=UsageFacetResponse)
def post_usage_facet_query(field: str, request: UsageFacetQuery, db: Session = Depends(get_db)):
    """Load a usage facet when its selected barcode scope is too large for a URL."""
    return get_usage_facet_options(
        field=field,
        cql=request.cql,
        scope_barcodes=request.scope_barcodes,
        search=request.search,
        report_period=request.report_period,
        start_date=request.start_date,
        end_date=request.end_date,
        group_by=request.group_by,
        facet_metric=request.facet_metric,
        sort_by_metric=request.sort_by_metric,
        previous_start_date=request.previous_start_date,
        previous_end_date=request.previous_end_date,
        limit=request.limit,
        offset=request.offset,
        db=db,
    )
