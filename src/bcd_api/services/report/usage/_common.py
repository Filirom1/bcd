"""Shared pure primitives for grouped Usage queries and the snapshot builder."""

from __future__ import annotations

import json
import unicodedata
from datetime import date, datetime, time
from typing import Any, Iterable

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


def normalize_label(value: str | None) -> str:
    """Conservative, accent-preserving normalization for comparison keys."""
    return " ".join(unicodedata.normalize("NFKC", value or "").split()).casefold()


def normalize_search_text(value: str | None) -> str:
    """Normalize free-text search consistently across the relational and snapshot paths."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    unaccented = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return " ".join(unaccented.split()).casefold()


def _search_tokens(search: str | None) -> tuple[str, ...]:
    if search is None:
        return ()
    if len(search) > 200:
        raise ValueError("Search text must be at most 200 characters")
    return tuple(normalize_search_text(search).split())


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
    publication_year_min: int | None,
    publication_year_max: int | None,
    acquired_from: date | None,
    acquired_to: date | None,
    language: str | None,
    condition: str | None,
    report_search: str | None = None,
    barcodes: list[str] | None = None,
    include_acquisition: bool = True,
    include_missing_publication_year: bool = False,
    include_missing_acquisition_date: bool = False,
    only_missing_last_inventoried_at: bool = False,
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
        if not selected:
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

    author_values = filters.get("author", set())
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
    if only_missing_last_inventoried_at:
        clauses.append(f"NULLIF({alias}.last_inventoried_at, '') IS NULL")
    if language:
        clauses.append(f"{alias}.language_key = ?")
        parameters.append(normalize_label(language))
    if condition == MISSING_KEY:
        clauses.append(f"({alias}.condition IS NULL OR {alias}.condition = '')")
    elif condition:
        clauses.append(f"{alias}.condition = ?")
        parameters.append(condition)
    selected_barcodes = sorted(
        {str(barcode).strip() for barcode in (barcodes or []) if str(barcode).strip()}
    )
    if selected_barcodes:
        clauses.append(f"{alias}.barcode IN (SELECT value FROM json_each(?))")
        parameters.append(json.dumps(selected_barcodes))
    tokens = _search_tokens(report_search)
    if tokens:
        clauses.append(
            f"({alias}.barcode = ? OR ("
            + " AND ".join(f"instr({alias}.search_text, ?) > 0" for _ in tokens)
            + "))"
        )
        parameters.extend([report_search.strip(), *tokens])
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
