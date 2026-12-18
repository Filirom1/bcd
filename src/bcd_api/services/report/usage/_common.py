"""Shared pure primitives for grouped Usage queries and the snapshot builder."""

from __future__ import annotations

import json
import unicodedata
from datetime import date, datetime, time
from typing import Any, Iterable

from src.shared.text_search import normalize_exact_text, normalize_search_text

GROUP_FIELDS = frozenset(
    {
        "item",
        "title",
        "shelf",
        "medium_type",
        "level",
        "target_audience",
        "author",
        "collection",
    }
)

FILTER_FIELDS = {"shelf", "medium_type", "level", "target_audience", "author", "collection"}
EXCLUDED_FILTER_FIELDS = frozenset({*FILTER_FIELDS, "language", "condition"})

FACET_FIELDS = FILTER_FIELDS | {
    "reader_age",
    "language",
    "condition",
    "publication_year",
    "acquisition_year",
    "crew_score",
}

MISSING_KEY = "__missing__"

MAX_FILTER_VALUES = 30

SNAPSHOT_PERIOD_COLUMNS = {
    "all": ("loans_all", "last_all"),
    "school_year_to_date": ("loans_school_year_to_date", "last_school_year_to_date"),
    "last_365_days": ("loans_365d", "last_365d"),
    "last_730_days": ("loans_730d", "last_730d"),
}

SEARCH_FIELD_SOURCES = {
    "title": ("b.title",),
    "subtitle": ("b.subtitle",),
    "creator": ("b.authors",),
    "identifier": ("b.isbn",),
    "contributor": ("b.illustrators",),
    "publisher": ("b.publisher",),
    "subject": ("b.keywords",),
    "description": ("b.description",),
    "series_number": ("b.series_number",),
    "language": ("b.language",),
    "country_code": ("b.country_code",),
    "binding_type": ("b.binding_type",),
    "dewey_number": ("b.dewey_number",),
    "dimensions": ("b.dimensions",),
    "physical_size": ("b.physical_size",),
    "type": ("b.medium_type",),
    "target_audience": ("b.target_audience",),
    "level": ("b.level",),
    "collection": ("b.collection",),
    "shelf": ("i.shelf_location",),
    "condition": ("i.condition",),
    "status": ("i.status",),
    "barcode": ("i.item_id",),
    "call_number": ("i.call_number",),
    "funding_source": ("i.funding_source",),
}


def normalize_label(value: str | None) -> str:
    """Conservative, accent-preserving normalization for comparison keys."""
    return " ".join(unicodedata.normalize("NFKC", value or "").split()).casefold()


def _search_tokens(search: str | None) -> tuple[str, ...]:
    if search is None:
        return ()
    if len(search) > 200:
        raise ValueError("Search text must be at most 200 characters")
    return tuple(normalize_search_text(search).split())


def _validate_search_fields_any(search_fields_any: dict[str, list[str]] | None) -> None:
    _validate_search_field_map(search_fields_any, "Unsupported CQL text search field")


def _validate_search_fields_any_groups(
    search_fields_any_groups: list[dict[str, list[str]]] | None,
) -> None:
    for group in search_fields_any_groups or []:
        _validate_search_fields_any(group)


def _validate_search_fields_all(search_fields_all: dict[str, list[str]] | None) -> None:
    _validate_search_field_map(search_fields_all, "Unsupported CQL text search field")


def _validate_search_fields_equal(search_fields_equal: dict[str, list[str]] | None) -> None:
    _validate_search_field_map(
        search_fields_equal, "Unsupported CQL equality search field", allow_all_fields=True
    )


def _validate_search_fields_exact(search_fields_exact: dict[str, list[str]] | None) -> None:
    _validate_search_field_map(
        search_fields_exact, "Unsupported CQL exact text search field", allow_all_fields=True
    )


def _validate_search_fields_none(search_fields_none: dict[str, list[str]] | None) -> None:
    _validate_search_field_map(
        search_fields_none, "Unsupported CQL not-equal text search field", allow_all_fields=True
    )


def _validate_search_fields_exact_none(
    search_fields_exact_none: dict[str, list[str]] | None,
) -> None:
    _validate_search_field_map(
        search_fields_exact_none,
        "Unsupported CQL exact not-equal text search field",
        allow_all_fields=True,
    )


def _validate_search_field_conditions(
    search_field_conditions: list[dict[str, Any]] | None,
) -> None:
    for condition in search_field_conditions or []:
        if not isinstance(condition, dict):
            raise ValueError("Invalid CQL field condition")
        field = condition.get("field")
        relation = condition.get("relation")
        values = condition.get("values")
        if (
            not isinstance(field, str)
            or field not in {*SEARCH_FIELD_SOURCES, "*", "publication_year"}
            or not isinstance(relation, str)
            or relation
            not in {
                "=",
                "all",
                "any",
                "==",
                "exact",
                "==/ignorecase",
                "exact/ignorecase",
                "year",
            }
            or not isinstance(values, list)
            or not values
            or len(values) > MAX_FILTER_VALUES
        ):
            raise ValueError("Invalid CQL field condition")
        if relation == "year":
            if field != "publication_year" or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 0
                for value in values
            ):
                raise ValueError("Publication-year conditions require whole years")
        elif any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError("CQL text conditions require non-empty string values")


def _validate_search_field_map(
    search_fields: dict[str, list[str]] | None,
    error_message: str,
    *,
    allow_all_fields: bool = False,
) -> None:
    if search_fields is None:
        return
    supported_fields = set(SEARCH_FIELD_SOURCES)
    if allow_all_fields:
        supported_fields.add("*")
    unsupported_fields = set(search_fields) - supported_fields
    if unsupported_fields:
        raise ValueError(error_message)
    for values in search_fields.values():
        for value in values:
            _search_tokens(value)


def _selected_values(values: Iterable[str] | None) -> set[str]:
    return {
        MISSING_KEY if value == MISSING_KEY else normalize_label(value) for value in (values or [])
    }


def _date_bound(day: date | None) -> str | None:
    return datetime.combine(day, time.min).isoformat(sep=" ") if day is not None else None


def _authors(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        # Some legacy rows contain a single unencoded author name.
        value = [raw]
    if not isinstance(value, list):
        value = [value] if isinstance(value, str) else []
    seen: set[str] = set()
    result = []
    for entry in value:
        label = " ".join(str(entry).split()) if entry is not None else ""
        key = normalize_label(label)
        if key and key not in seen:
            result.append(label)
            seen.add(key)
    return result


def _snapshot_filter_clause(
    filters: dict[str, set[str]],
    *,
    exclude_filters: dict[str, set[str]] | None = None,
    publication_year_min: int | None,
    publication_year_max: int | None,
    acquired_from: date | None,
    acquired_to: date | None,
    language: str | None,
    condition: str | None,
    report_search: str | None = None,
    report_search_any: list[str] | None = None,
    report_search_any_groups: list[dict[str, Any]] | None = None,
    report_search_fields_any: dict[str, list[str]] | None = None,
    report_search_fields_any_groups: list[dict[str, list[str]]] | None = None,
    report_search_fields_all: dict[str, list[str]] | None = None,
    report_search_field_conditions: list[dict[str, Any]] | None = None,
    report_search_fields_equal: dict[str, list[str]] | None = None,
    report_search_fields_exact: dict[str, list[str]] | None = None,
    report_search_fields_none: dict[str, list[str]] | None = None,
    report_search_fields_exact_none: dict[str, list[str]] | None = None,
    title_search: str | None = None,
    barcode_constraints: list[list[str]] | None = None,
    barcode_exclusions: list[list[str]] | None = None,
    scope_barcodes: list[str] | None = None,
    publication_year_not_equal: list[float] | None = None,
    acquired_not_equal: list[date] | None = None,
    crew_score_not_equal: list[float] | None = None,
    reader_age_not_equal: list[int] | None = None,
    report_start_date: date | None = None,
    report_end_date: date | None = None,
    include_acquisition: bool = True,
    include_missing_publication_year: bool = False,
    only_present_publication_year: bool = False,
    include_missing_acquisition_date: bool = False,
    only_present_acquisition_date: bool = False,
    only_missing_last_inventoried_at: bool = False,
    only_present_last_inventoried_at: bool = False,
    alias: str = "f",
) -> tuple[str, tuple[Any, ...]]:
    """Build parameterized predicates over the fixed analytics read-model schema."""
    clauses: list[str] = []
    parameters: list[Any] = []
    key_columns = {
        "shelf": "shelf_key",
        "medium_type": "medium_type_key",
        "level": "level_key",
        "target_audience": "target_audience_key",
        "collection": "collection_key",
    }
    for field, column in key_columns.items():
        selected = filters.get(field, set())
        excluded = _selected_values((exclude_filters or {}).get(field))
        if not selected:
            if excluded:
                clauses.append(f"{alias}.{column} NOT IN ({', '.join('?' for _ in excluded)})")
                parameters.extend(sorted(excluded))
            continue
        values = sorted(selected - {MISSING_KEY})
        alternatives = []
        if values:
            alternatives.append(f"{alias}.{column} IN ({', '.join('?' for _ in values)})")
            parameters.extend(values)
        if MISSING_KEY in selected:
            alternatives.append(f"{alias}.{column} = ?")
            parameters.append(MISSING_KEY)
        clauses.append("(" + " OR ".join(alternatives) + ")")
        if excluded:
            clauses.append(f"{alias}.{column} NOT IN ({', '.join('?' for _ in excluded)})")
            parameters.extend(sorted(excluded))

    author_values = filters.get("author", set())
    excluded_authors = _selected_values((exclude_filters or {}).get("author"))
    if author_values:
        alternatives = []
        values = sorted(author_values - {MISSING_KEY})
        if values:
            placeholders = ", ".join("?" for _ in values)
            alternatives.append(
                f"EXISTS (SELECT 1 FROM json_each({alias}.author_pairs_json) AS a "
                f"WHERE json_extract(a.value, '$.key') IN ({placeholders}))"
            )
            parameters.extend(values)
        if MISSING_KEY in author_values:
            alternatives.append(f"json_array_length({alias}.author_pairs_json) = 0")
        clauses.append("(" + " OR ".join(alternatives) + ")")
    if excluded_authors:
        excluded = sorted(excluded_authors - {MISSING_KEY})
        if excluded:
            placeholders = ", ".join("?" for _ in excluded)
            clauses.append(
                f"NOT EXISTS (SELECT 1 FROM json_each({alias}.author_pairs_json) AS a "
                f"WHERE json_extract(a.value, '$.key') IN ({placeholders}))"
            )
            parameters.extend(excluded)
        if MISSING_KEY in excluded_authors:
            clauses.append(f"json_array_length({alias}.author_pairs_json) > 0")

    publication_bounds = []
    if publication_year_min is not None:
        publication_bounds.append(f"{alias}.publication_year >= ?")
        parameters.append(publication_year_min)
    if publication_year_max is not None:
        publication_bounds.append(f"{alias}.publication_year <= ?")
        parameters.append(publication_year_max)
    if include_missing_publication_year:
        clauses.append(
            f"({alias}.publication_year IS NULL OR "
            + (f"({' AND '.join(publication_bounds)})" if publication_bounds else "0")
            + ")"
        )
    else:
        clauses.extend(publication_bounds)
    if only_present_publication_year:
        clauses.append(f"{alias}.publication_year IS NOT NULL")
    for excluded_year in publication_year_not_equal or []:
        clauses.append(f"NOT COALESCE({alias}.publication_year = ?, 0)")
        parameters.append(excluded_year)

    acquisition_date_expression = f"NULLIF({alias}.acquisition_date, '')"
    acquisition_bounds = []
    if include_acquisition and acquired_from is not None:
        acquisition_bounds.append(f"{acquisition_date_expression} >= ?")
        parameters.append(acquired_from.isoformat())
    if include_acquisition and acquired_to is not None:
        acquisition_bounds.append(f"{acquisition_date_expression} <= ?")
        parameters.append(acquired_to.isoformat())
    if include_acquisition and include_missing_acquisition_date:
        clauses.append(
            f"({acquisition_date_expression} IS NULL OR "
            + (f"({' AND '.join(acquisition_bounds)})" if acquisition_bounds else "0")
            + ")"
        )
    else:
        clauses.extend(acquisition_bounds)
    if include_acquisition and only_present_acquisition_date:
        clauses.append(f"{acquisition_date_expression} IS NOT NULL")
    if include_acquisition:
        for excluded_date in acquired_not_equal or []:
            clauses.append(f"NOT COALESCE({acquisition_date_expression} = ?, 0)")
            parameters.append(excluded_date.isoformat())
    if only_missing_last_inventoried_at:
        clauses.append(f"NULLIF({alias}.last_inventoried_at, '') IS NULL")
    if only_present_last_inventoried_at:
        clauses.append(f"NULLIF({alias}.last_inventoried_at, '') IS NOT NULL")
    for excluded_score in crew_score_not_equal or []:
        clauses.append(f"NOT COALESCE({alias}.crew_score = ?, 0)")
        parameters.append(excluded_score)
    for excluded_age in reader_age_not_equal or []:
        age_match = [
            f"age.item_pk = {alias}.item_pk",
            "age.reader_age = ?",
        ]
        age_parameters: list[Any] = [excluded_age]
        if report_start_date is not None:
            age_match.append("age.checkout_date >= ?")
            age_parameters.append(_date_bound(report_start_date))
        if report_end_date is not None:
            age_match.append("age.checkout_date < ?")
            age_parameters.append(_date_bound(report_end_date))
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM main.bcd_usage_age_loan_dates AS age WHERE "
            + " AND ".join(age_match)
            + ")"
        )
        parameters.extend(age_parameters)
    if language:
        clauses.append(f"{alias}.language_key = ?")
        parameters.append(normalize_label(language))
    if "language" in (exclude_filters or {}):
        excluded_languages = sorted(
            {normalize_label(value) for value in (exclude_filters or {})["language"]}
        )
        if excluded_languages:
            clauses.append(
                f"{alias}.language_key NOT IN ({', '.join('?' for _ in excluded_languages)})"
            )
            parameters.extend(excluded_languages)
    if condition == MISSING_KEY:
        clauses.append(f"({alias}.condition IS NULL OR {alias}.condition = '')")
    elif condition:
        clauses.append(f"{alias}.condition = ?")
        parameters.append(condition)
    excluded_conditions = _selected_values((exclude_filters or {}).get("condition"))
    if MISSING_KEY in excluded_conditions:
        clauses.append(f"NULLIF({alias}.condition, '') IS NOT NULL")
    for excluded_condition in sorted(excluded_conditions - {MISSING_KEY}):
        clauses.append(f"COALESCE({alias}.condition, '') <> ?")
        parameters.append(excluded_condition)
    barcode_sets = [*(barcode_constraints or [])]
    if scope_barcodes:
        barcode_sets.append(scope_barcodes)
    for barcode_set in barcode_sets:
        selected_barcodes = sorted(
            {str(barcode).strip() for barcode in barcode_set if str(barcode).strip()}
        )
        if not selected_barcodes:
            clauses.append("0")
            continue
        clauses.append(f"{alias}.barcode IN (SELECT value FROM json_each(?))")
        parameters.append(json.dumps(selected_barcodes))
    for barcode_set in barcode_exclusions or []:
        excluded_barcodes = sorted(
            {str(barcode).strip() for barcode in barcode_set if str(barcode).strip()}
        )
        if excluded_barcodes:
            clauses.append(f"NOT COALESCE({alias}.barcode IN (SELECT value FROM json_each(?)), 0)")
            parameters.append(json.dumps(excluded_barcodes))
    tokens = _search_tokens(report_search)
    if tokens:
        clauses.append(
            "(" + " AND ".join(f"instr({alias}.search_text, ?) > 0" for _ in tokens) + ")"
        )
        parameters.extend(tokens)
    any_groups = tuple(
        group
        for value in dict.fromkeys(report_search_any or [])
        if (group := _search_tokens(value))
    )
    if any_groups:
        clauses.append(
            "("
            + " OR ".join(
                "(" + " AND ".join(f"instr({alias}.search_text, ?) > 0" for _ in group) + ")"
                for group in any_groups
            )
            + ")"
        )
        parameters.extend(token for group in any_groups for token in group)
    for group in report_search_any_groups or []:
        relation = group.get("relation", "=")
        values = group.get("values", [])
        if relation == "any":
            phrase_groups = tuple(
                (token,) for value in dict.fromkeys(values) for token in _search_tokens(value)
            )
        elif relation == "exact":
            exact_values = tuple(
                dict.fromkeys(
                    normalize_exact_text(value) for value in values if normalize_exact_text(value)
                )
            )
            exact_fields = [
                f"json_extract({alias}.search_fields_exact_json, '$.{field}')"
                for field in SEARCH_FIELD_SOURCES
            ]
            exact_matches = [
                f"EXISTS (SELECT 1 FROM json_each({exact_field}) AS exact_value "
                "WHERE exact_value.value = ?)"
                for exact_field in exact_fields
                for _ in exact_values
            ]
            if exact_matches:
                clauses.append("(" + " OR ".join(exact_matches) + ")")
                parameters.extend(value for _ in exact_fields for value in exact_values)
            continue
        else:
            phrase_groups = tuple(
                tokens for value in dict.fromkeys(values) if (tokens := _search_tokens(value))
            )
        if phrase_groups:
            clauses.append(
                "("
                + " OR ".join(
                    "(" + " AND ".join(f"instr({alias}.search_text, ?) > 0" for _ in tokens) + ")"
                    for tokens in phrase_groups
                )
                + ")"
            )
            parameters.extend(token for tokens in phrase_groups for token in tokens)
    if report_search_fields_any:
        _validate_search_fields_any(report_search_fields_any)
        for field, values in report_search_fields_any.items():
            tokens = tuple(
                dict.fromkeys(token for value in values for token in _search_tokens(value))
            )
            if not tokens:
                continue
            search_field = f"json_extract({alias}.search_fields_json, '$.{field}')"
            clauses.append("(" + " OR ".join(f"instr({search_field}, ?) > 0" for _ in tokens) + ")")
            parameters.extend(tokens)
    for group in report_search_fields_any_groups or []:
        _validate_search_fields_any(group)
        matches = []
        group_parameters = []
        for field, values in group.items():
            tokens = tuple(
                dict.fromkeys(token for value in values for token in _search_tokens(value))
            )
            if not tokens:
                continue
            search_field = f"json_extract({alias}.search_fields_json, '$.{field}')"
            matches.extend(f"instr({search_field}, ?) > 0" for _ in tokens)
            group_parameters.extend(tokens)
        if matches:
            clauses.append("(" + " OR ".join(matches) + ")")
            parameters.extend(group_parameters)
    if report_search_fields_all:
        _validate_search_fields_all(report_search_fields_all)
        for field, values in report_search_fields_all.items():
            search_field = f"json_extract({alias}.search_fields_json, '$.{field}')"
            all_groups: list[str] = []
            all_parameters: list[str] = []
            for value in values:
                tokens = _search_tokens(value)
                if not tokens:
                    continue
                all_groups.append(
                    "(" + " AND ".join(f"instr({search_field}, ?) > 0" for _ in tokens) + ")"
                )
                all_parameters.extend(tokens)
            if all_groups:
                clauses.append("(" + " OR ".join(all_groups) + ")")
                parameters.extend(all_parameters)
    for condition in report_search_field_conditions or []:
        field = condition["field"]
        relation = condition["relation"]
        values = condition["values"]
        if relation == "year":
            clauses.append(f"{alias}.publication_year IN ({', '.join('?' for _ in values)})")
            parameters.extend(values)
            continue
        fields = SEARCH_FIELD_SOURCES if field == "*" else {field: ()}
        if relation in {"=", "all", "any"}:
            alternatives = []
            condition_parameters = []
            match_relation = "all" if relation == "=" else relation
            for search_field in fields:
                field_value = f"json_extract({alias}.search_fields_json, '$.{search_field}')"
                for value in values:
                    tokens = _search_tokens(value)
                    if not tokens:
                        continue
                    if match_relation == "all":
                        alternatives.append(
                            "(" + " AND ".join(f"instr({field_value}, ?) > 0" for _ in tokens) + ")"
                        )
                        condition_parameters.extend(tokens)
                    else:
                        alternatives.extend(f"instr({field_value}, ?) > 0" for _ in tokens)
                        condition_parameters.extend(tokens)
            if alternatives:
                clauses.append("(" + " OR ".join(alternatives) + ")")
                parameters.extend(condition_parameters)
            continue
        case_insensitive = relation.endswith("/ignorecase")
        exact_json = "search_fields_equal_json" if case_insensitive else "search_fields_exact_json"
        exact_values = [
            normalize_search_text(value) if case_insensitive else normalize_exact_text(value)
            for value in values
        ]
        alternatives = []
        condition_parameters = []
        for search_field in fields:
            exact_field = f"json_extract({alias}.{exact_json}, '$.{search_field}')"
            for value in exact_values:
                if not value:
                    continue
                alternatives.append(
                    f"EXISTS (SELECT 1 FROM json_each({exact_field}) AS condition_value "
                    "WHERE condition_value.value = ?)"
                )
                condition_parameters.append(value)
        if alternatives:
            clauses.append("(" + " OR ".join(alternatives) + ")")
            parameters.extend(condition_parameters)
    if report_search_fields_equal:
        _validate_search_fields_equal(report_search_fields_equal)
        for field, values in report_search_fields_equal.items():
            normalized_values = tuple(
                dict.fromkeys(
                    normalize_search_text(value) for value in values if normalize_search_text(value)
                )
            )
            if not normalized_values:
                continue
            fields = SEARCH_FIELD_SOURCES if field == "*" else {field: ()}
            exact_fields = [
                f"json_extract({alias}.search_fields_equal_json, '$.{search_field}')"
                for search_field in fields
            ]
            clauses.append(
                "("
                + " OR ".join(
                    f"EXISTS (SELECT 1 FROM json_each({exact_field}) AS equal_value "
                    "WHERE equal_value.value = ?)"
                    for exact_field in exact_fields
                    for _ in normalized_values
                )
                + ")"
            )
            parameters.extend(value for _ in exact_fields for value in normalized_values)
    if report_search_fields_exact:
        _validate_search_fields_exact(report_search_fields_exact)
        for field, values in report_search_fields_exact.items():
            exact_values = tuple(
                dict.fromkeys(
                    normalize_exact_text(value) for value in values if normalize_exact_text(value)
                )
            )
            if not exact_values:
                continue
            fields = SEARCH_FIELD_SOURCES if field == "*" else {field: ()}
            exact_fields = [
                f"json_extract({alias}.search_fields_exact_json, '$.{search_field}')"
                for search_field in fields
            ]
            clauses.append(
                "("
                + " OR ".join(
                    f"EXISTS (SELECT 1 FROM json_each({exact_field}) AS exact_value "
                    "WHERE exact_value.value = ?)"
                    for exact_field in exact_fields
                    for _ in exact_values
                )
                + ")"
            )
            parameters.extend(value for _ in exact_fields for value in exact_values)
    if report_search_fields_none:
        _validate_search_fields_none(report_search_fields_none)
        for field, values in report_search_fields_none.items():
            fields = {field: ()} if field != "*" else SEARCH_FIELD_SOURCES
            for value in values:
                tokens = _search_tokens(value)
                if not tokens:
                    continue
                exact_fields = [
                    f"json_extract({alias}.search_fields_json, '$.{search_field}')"
                    for search_field in fields
                ]
                positive_match = [
                    "(" + " AND ".join(f"instr({search_field}, ?) > 0" for _ in tokens) + ")"
                    for search_field in exact_fields
                ]
                clauses.append("NOT COALESCE((" + " OR ".join(positive_match) + "), 0)")
                parameters.extend(token for _ in exact_fields for token in tokens)
    if report_search_fields_exact_none:
        _validate_search_fields_exact_none(report_search_fields_exact_none)
        for field, values in report_search_fields_exact_none.items():
            fields = {field: ()} if field != "*" else SEARCH_FIELD_SOURCES
            for value in values:
                normalized = normalize_exact_text(value)
                if not normalized:
                    continue
                exact_fields = [
                    f"json_extract({alias}.search_fields_exact_json, '$.{search_field}')"
                    for search_field in fields
                ]
                positive_match = [
                    f"EXISTS (SELECT 1 FROM json_each({exact_field}) AS exact_value "
                    "WHERE exact_value.value = ?)"
                    for exact_field in exact_fields
                ]
                clauses.append("NOT COALESCE((" + " OR ".join(positive_match) + "), 0)")
                parameters.extend(normalized for _ in exact_fields)
    title_tokens = _search_tokens(title_search)
    if title_tokens:
        title_field = f"json_extract({alias}.search_fields_json, '$.title')"
        clauses.extend(f"instr({title_field}, ?) > 0" for _ in title_tokens)
        parameters.extend(title_tokens)
    return " AND ".join(clauses) if clauses else "1=1", tuple(parameters)


def _append_crew_score_criteria(
    where_sql: str,
    where_params: list[Any],
    *,
    crew_score_min: int | None,
    crew_score_max: int | None,
    alias: str = "f",
) -> tuple[str, list[Any]]:
    if crew_score_min is not None:
        where_sql += f" AND {alias}.crew_score>=?"
        where_params.append(crew_score_min)
    if crew_score_max is not None:
        where_sql += f" AND {alias}.crew_score<=?"
        where_params.append(crew_score_max)
    return where_sql, where_params
