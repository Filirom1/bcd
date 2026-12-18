"""Usage-report context set for the shared CQL parser."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil, floor, isfinite, nextafter
from typing import Any

from src.shared.cql_registry import (
    CqlFieldDefinition,
    get_cql_field,
    localized_cql_fields,
    localized_cql_values,
    normalize_cql_value,
)
from src.shared.text_search import normalize_exact_text, normalize_search_text
from src.shared.validators import validate_id_format

from ...catalog._validation import normalize_item_id
from ...cql import Boolean, Expression, ParsedCQL, Term, parse_cql, prepare_cql_query
from ._common import SEARCH_FIELD_SOURCES


@dataclass(frozen=True)
class FieldSpec:
    """One index supported by a query context and its report adapter."""

    definition: CqlFieldDefinition
    filter_field: str
    option_field: str | None = None
    sort_by: str | None = None
    search_key: str | None = None

    @property
    def index(self) -> str:
        return self.definition.index

    @property
    def value_type(self) -> str:
        return self.definition.type_for("usage")

    @property
    def relations(self) -> tuple[str, ...]:
        return self.definition.relations_for("usage")


def _usage_field(
    index: str,
    filter_field: str,
    option_field: str | None = None,
    sort_by: str | None = None,
    search_key: str | None = None,
) -> FieldSpec:
    return FieldSpec(
        get_cql_field(index, "usage"),
        filter_field,
        option_field=option_field,
        sort_by=sort_by,
        search_key=search_key,
    )


_TEXT_RELATIONS = ("=", "==", "exact", "<>")
_USAGE_FIELDS = (
    _usage_field("cql.serverChoice", "search", sort_by="label"),
    _usage_field("dc.type", "medium_type", "medium_type", search_key="type"),
    _usage_field("dc.title", "title_search", "dc.title", sort_by="label", search_key="title"),
    _usage_field("dc.subtitle", "subtitle_search", "dc.subtitle", search_key="subtitle"),
    _usage_field("dc.language", "language", "language", search_key="language"),
    _usage_field("dc.creator", "author", "author", search_key="creator"),
    _usage_field("dc.identifier", "identifier_search", search_key="identifier"),
    _usage_field("dc.contributor", "contributor_search", search_key="contributor"),
    _usage_field("dc.publisher", "publisher_search", search_key="publisher"),
    _usage_field("dc.subject", "subject_search", search_key="subject"),
    _usage_field("dc.description", "description_search", search_key="description"),
    _usage_field("dc.coverage", "country_search", search_key="country_code"),
    _usage_field("bcd.bindingType", "binding_search", search_key="binding_type"),
    _usage_field("bcd.deweyNumber", "dewey_search", search_key="dewey_number"),
    _usage_field("bcd.dimensions", "dimensions_search", search_key="dimensions"),
    _usage_field("bcd.physicalSize", "physical_size_search", search_key="physical_size"),
    _usage_field("bcd.seriesNumber", "series_number_search", search_key="series_number"),
    _usage_field("dc.date", "publication_year", "publication_year"),
    _usage_field("bcd.shelf", "shelf", "shelf", search_key="shelf"),
    _usage_field("bcd.level", "level", "level", search_key="level"),
    _usage_field(
        "bcd.targetAudience", "target_audience", "target_audience", search_key="target_audience"
    ),
    _usage_field("bcd.collection", "collection", "collection", search_key="collection"),
    _usage_field("bcd.condition", "condition", "condition", search_key="condition"),
    _usage_field("bcd.status", "status_search", search_key="status"),
    _usage_field("bcd.callNumber", "call_number_search", search_key="call_number"),
    _usage_field("bcd.fundingSource", "funding_source_search", search_key="funding_source"),
    _usage_field("bcd.readerAge", "reader_age", "reader_age"),
    _usage_field("bcd.acquired", "acquired"),
    _usage_field("bcd.barcode", "barcode_constraints", search_key="barcode"),
    _usage_field("bcd.crewScore", "crew_score", "crew_score", "crew_score"),
    _usage_field("bcd.lastInventoried", "last_inventoried"),
    _usage_field("bcd.missingPublicationYear", "missing_publication_year"),
    _usage_field("bcd.missingAcquisitionDate", "missing_acquisition_date"),
    _usage_field("bcd.missingLastInventoried", "missing_last_inventoried"),
    _usage_field("stats.copyCount", "copy_count", sort_by="copies"),
    _usage_field("stats.loanCount", "loan_count", sort_by="loans"),
    _usage_field("stats.loanCount730d", "loan_count_730d"),
    _usage_field("stats.loanCountAll", "loan_count_all"),
    _usage_field("stats.rotation", "rotation", sort_by="rotation"),
    _usage_field("stats.rotation730d", "rotation_730d"),
    _usage_field("stats.loanShare", "loan_share", sort_by="loan_share"),
    _usage_field("stats.holdingsShare", "holdings_share", sort_by="holdings_share"),
    _usage_field("stats.inactiveProportion", "inactive_proportion", sort_by="inactive_proportion"),
)
_FIELDS_BY_INDEX = {spec.index.lower(): spec for spec in _USAGE_FIELDS}
_CANONICAL_INDEXES = {index: spec.filter_field for index, spec in _FIELDS_BY_INDEX.items()}
_FIELD_SPECS_BY_FILTER_FIELD = {spec.filter_field: spec for spec in _USAGE_FIELDS}
_SORT_INDEXES = {index: spec.sort_by for index, spec in _FIELDS_BY_INDEX.items() if spec.sort_by}


def usage_cql_schema(language: str = "fr") -> dict[str, Any]:
    """Return the active usage-context indexes, relations, and language aliases."""
    aliases = _localized_fields(language)
    return {
        "indexes": [
            {
                "index": spec.index,
                "type": spec.value_type,
                "relations": list(spec.relations),
                "repeatable": get_cql_field(spec.index, "usage").repeatable,
                "normalization": get_cql_field(spec.index, "usage").normalization,
                "searchKey": spec.search_key,
                "optionField": spec.option_field,
                "sortable": spec.sort_by is not None,
            }
            for spec in _USAGE_FIELDS
        ],
        "aliases": aliases,
    }


_RANGE_FIELDS = {
    "publication_year": ("publication_year_min", "publication_year_max", 9999),
    "copy_count": ("copy_count_min", "copy_count_max", 1_000_000_000),
    "loan_count": ("loan_count_min", "loan_count_max", 1_000_000_000),
    "loan_count_730d": ("loan_count_730d_min", "loan_count_730d_max", 1_000_000_000),
    "loan_count_all": ("loan_count_all_min", "loan_count_all_max", 1_000_000_000),
    "rotation": ("rotation_min", "rotation_max", 10000),
    "rotation_730d": ("rotation_730d_min", "rotation_730d_max", 10000),
    "loan_share": ("loan_share_min", "loan_share_max", 1),
    "holdings_share": ("holdings_share_min", "holdings_share_max", 1),
    "inactive_proportion": ("inactive_proportion_min", "inactive_proportion_max", 1),
    "crew_score": ("crew_score_min", "crew_score_max", 9),
}
_INTEGER_RANGE_FIELDS = frozenset(
    {
        "publication_year",
        "copy_count",
        "loan_count",
        "loan_count_730d",
        "loan_count_all",
        "crew_score",
    }
)
_DECIMAL_RANGE_FIELDS = frozenset(_RANGE_FIELDS) - _INTEGER_RANGE_FIELDS
_TEXT_FIELDS = {
    "shelf",
    "medium_type",
    "level",
    "target_audience",
    "author",
    "collection",
    "language",
    "condition",
    "search",
    "title_search",
    "subtitle_search",
    "barcode_constraints",
    "identifier_search",
    "contributor_search",
    "publisher_search",
    "subject_search",
    "description_search",
    "country_search",
    "binding_search",
    "dewey_search",
    "dimensions_search",
    "physical_size_search",
    "series_number_search",
    "status_search",
    "call_number_search",
    "funding_source_search",
}
_UI_FACET_LIST_FIELDS = {
    "shelf",
    "medium_type",
    "level",
    "target_audience",
    "author",
    "collection",
}
_CASE_INSENSITIVE_FACET_FIELDS = _UI_FACET_LIST_FIELDS | {"language", "condition"}
_CANONICAL_VALUE_ALIASES = {
    "condition": {
        "good": "good",
        "damaged": "damaged",
        "__missing__": "__missing__",
    },
    "boolean": {"true": "true", "false": "false"},
    "status": {
        "available": "available",
        "on_loan": "on_loan",
        "on_hold": "on_hold",
        "in_repair": "in_repair",
        "lost": "lost",
        "withdrawn": "withdrawn",
    },
}


def _is_case_insensitive_facet_group(terms: list[Term], alias_lookup: dict[str, str]) -> bool:
    return bool(terms) and all(
        alias_lookup.get(term.index.lower()) in _CASE_INSENSITIVE_FACET_FIELDS
        and term.relation in {"==", "exact"}
        and len(term.modifiers) == 1
        and term.modifiers[0].name.lower() == "ignorecase"
        for term in terms
    )


def _normalized_facet_values(values: list[str]) -> set[str]:
    return {normalize_search_text(value) for value in values}


def _conjuncts(expression: Expression, alias_lookup: dict[str, str]) -> list[list[Term]]:
    """Flatten ANDs and allow OR only between values of the same index."""
    pending = [expression]
    groups: list[Expression] = []
    while pending:
        node = pending.pop()
        if isinstance(node, Boolean) and node.modifiers:
            raise ValueError("CQL boolean modifiers are not supported by the usage context")
        if isinstance(node, Boolean) and node.operator == "and":
            pending.extend((node.right, node.left))
        elif isinstance(node, Boolean) and node.operator == "prox":
            raise ValueError("CQL PROX is not supported by the usage report context")
        elif isinstance(node, Boolean) and node.operator == "or":
            groups.append(node)
        elif isinstance(node, Boolean) and node.operator == "not":
            inverted_relations = {
                "=": "<>",
                "==": "<>",
                "exact": "<>",
                "<>": "=",
                ">": "<=",
                ">=": "<",
                "<": ">=",
                "<=": ">",
            }
            negated_terms = []
            for term in _or_terms(node.right):
                if term.modifiers:
                    raise ValueError("CQL NOT does not support relation modifiers in this context")
                relation = inverted_relations.get(term.relation)
                if relation is None:
                    raise ValueError("CQL NOT supports simple field comparisons only")
                canonical_field = alias_lookup.get(term.index.lower())
                if term.relation in {"==", "exact"} and canonical_field in _TEXT_FIELDS:
                    relation = "not_exact"
                negated_terms.append(Term(term.index, relation, term.value))
            pending.extend(reversed(negated_terms))
            pending.append(node.left)
        else:
            groups.append(node)

    result = []
    for group in groups:
        terms = _or_terms(group)
        if any(term.modifiers for term in terms) and not _is_case_insensitive_facet_group(
            terms, alias_lookup
        ):
            raise ValueError("CQL relation modifiers are not supported by the usage context")
        indexes = {alias_lookup.get(term.index.lower(), term.index.lower()) for term in terms}
        if len(indexes) != 1:
            if indexes not in (
                {"publication_year", "missing_publication_year"},
                {"acquired", "missing_acquisition_date"},
            ):
                raise ValueError("CQL OR can combine values from one field only")
        result.append(terms)
    return result


def _validate_missing_date_conjunctions(
    expression: Expression, alias_lookup: dict[str, str]
) -> None:
    pending = [expression]
    conjuncts = []
    while pending:
        node = pending.pop()
        if isinstance(node, Boolean) and node.operator == "and" and not node.modifiers:
            pending.extend((node.right, node.left))
        else:
            conjuncts.append(node)
    fields = set()
    for node in conjuncts:
        if isinstance(node, Term):
            field = alias_lookup.get(node.index.lower())
            if field:
                fields.add(field)
    if "publication_year" in fields and "missing_publication_year" in fields:
        raise ValueError(
            "Use OR, not AND, to include records without a publication year alongside a year range"
        )
    if "acquired" in fields and "missing_acquisition_date" in fields:
        raise ValueError(
            "Use OR, not AND, to include records without an acquisition date alongside a date range"
        )


def _or_terms(expression: Expression) -> list[Term]:
    pending = [expression]
    terms = []
    while pending:
        node = pending.pop()
        if isinstance(node, Term):
            terms.append(node)
        elif isinstance(node, Boolean) and node.modifiers:
            raise ValueError("CQL boolean modifiers are not supported by the usage context")
        elif isinstance(node, Boolean) and node.operator == "or":
            pending.extend((node.right, node.left))
        else:
            raise ValueError("CQL OR can combine simple field comparisons only")
    return terms


def _number(value: str, field: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"{field} requires a number") from exc
    if not isfinite(parsed) or parsed < 0:
        raise ValueError(f"{field} requires a finite non-negative number")
    return parsed


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Acquisition date must use YYYY-MM-DD") from exc


def _merge_or_intervals(intervals, *, adjacent_step):
    intervals.sort(key=lambda interval: (interval[0] is not None, interval[0]))
    merged = []
    for lower, upper in intervals:
        if lower is not None and upper is not None and lower > upper:
            continue
        if not merged:
            merged.append([lower, upper])
            continue
        previous = merged[-1]
        separates = (
            previous[1] is not None and lower is not None and lower > previous[1] + adjacent_step
        )
        if separates:
            raise ValueError("This CQL OR range cannot be represented by usage filters")
        if previous[1] is None or upper is None:
            previous[1] = None
        else:
            previous[1] = max(previous[1], upper)
    if not merged:
        raise ValueError("This CQL OR range matches no values")
    if len(merged) != 1:
        raise ValueError("This CQL OR range cannot be represented by usage filters")
    return tuple(merged[0])


def _numeric_or_interval(group: list[Term], field: str):
    low_key, high_key, limit = _RANGE_FIELDS[field]
    intervals = []
    for term in group:
        relation = term.relation
        if relation == "within":
            parts = term.value.split()
            if len(parts) != 2:
                raise ValueError(f"{field} within needs two numbers")
            lower, upper = (_number(part, field) for part in parts)
        elif relation in {"=", "==", "exact"}:
            lower = upper = _number(term.value, field)
        elif relation in {">", ">=", "<", "<="}:
            value = _number(term.value, field)
            lower, upper = None, None
            if relation in {">", ">="}:
                lower = (
                    floor(value) + 1
                    if field in _INTEGER_RANGE_FIELDS and relation == ">"
                    else nextafter(value, float("inf")) if relation == ">" else value
                )
            else:
                upper = (
                    ceil(value) - 1
                    if field in _INTEGER_RANGE_FIELDS and relation == "<"
                    else nextafter(value, float("-inf")) if relation == "<" else value
                )
        else:
            raise ValueError(f"{field} does not support this CQL OR relation")
        if lower is not None and lower > limit or upper is not None and upper > limit:
            raise ValueError(f"{field} is out of range")
        intervals.append((lower, upper))
    step = 1 if field in _INTEGER_RANGE_FIELDS else 0
    return _merge_or_intervals(intervals, adjacent_step=step), (low_key, high_key)


def _date_or_interval(group: list[Term]):
    intervals = []
    for term in group:
        relation = term.relation
        if relation == "within":
            parts = term.value.split()
            if len(parts) != 2:
                raise ValueError("bcd.acquired within needs two ISO dates")
            lower, upper = (_date(part) for part in parts)
        elif relation in {"=", "==", "exact"}:
            lower = upper = _date(term.value)
        elif relation in {">", ">=", "<", "<="}:
            value = _date(term.value)
            lower, upper = None, None
            if relation in {">", ">="}:
                lower = value + timedelta(days=1) if relation == ">" else value
            else:
                upper = value - timedelta(days=1) if relation == "<" else value
        else:
            raise ValueError("bcd.acquired does not support this CQL OR relation")
        intervals.append((lower, upper))
    return _merge_or_intervals(intervals, adjacent_step=timedelta(days=1))


def _missing_date_or_filters(
    group: list[Term],
    *,
    date_field: str,
    missing_field: str,
    alias_lookup: dict[str, str],
    boolean_aliases: dict[str, str],
) -> dict[str, Any]:
    range_terms = [term for term in group if alias_lookup.get(term.index.lower()) == date_field]
    missing_terms = [
        term for term in group if alias_lookup.get(term.index.lower()) == missing_field
    ]
    if len(missing_terms) != 1 or not range_terms:
        raise ValueError("CQL OR can combine one date range with one missing-date condition")
    missing_term = missing_terms[0]
    missing_value = boolean_aliases.get(normalize_search_text(missing_term.value))
    if missing_term.relation not in _TEXT_RELATIONS or missing_value is None:
        raise ValueError(f"{missing_term.index} expects = or <> true/false")
    includes_missing = (missing_value == "true") != (missing_term.relation == "<>")
    if not includes_missing:
        only_present = {
            "publication_year": "only_present_publication_year",
            "acquired": "only_present_acquisition_date",
        }[date_field]
        return {only_present: True}

    if date_field == "publication_year":
        (lower, upper), (low_key, high_key) = _numeric_or_interval(range_terms, date_field)
    else:
        lower, upper = _date_or_interval(range_terms)
        low_key, high_key = "acquired_from", "acquired_to"
    if lower is None and upper is None:
        return {}
    include_missing = {
        "publication_year": "include_missing_publication_year",
        "acquired": "include_missing_acquisition_date",
    }[date_field]
    return {
        low_key: lower,
        high_key: upper,
        include_missing: True,
    }


def _search_item_id(
    value: str,
    prefix: str | None,
    validation_regex: str,
    *,
    allow_unprefixed: bool = False,
) -> str | None:
    cleaned = value.strip()
    normalized = normalize_item_id(cleaned, prefix)
    prefixes = (prefix or "").split()
    prefixed = any(cleaned.startswith(item) and len(cleaned) > len(item) for item in prefixes)
    accepted_format = validate_id_format(normalized, validation_regex) or bool(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", normalized)
        and (prefixed or allow_unprefixed or any(character.isdigit() for character in normalized))
    )
    if not accepted_format or (not prefixed and not allow_unprefixed):
        return None
    return normalized


def _localized_fields(language: str | None) -> dict[str, str]:
    return localized_cql_fields(language, "usage")


def _eq(relation: str) -> bool:
    return relation in {"=", "==", "exact"}


def _alias_lookup(language: str | None) -> dict[str, str]:
    aliases = {
        **_localized_fields("fr"),
        **_localized_fields("en"),
    }
    return {
        **_CANONICAL_INDEXES,
        **{alias.lower(): _CANONICAL_INDEXES[target.lower()] for alias, target in aliases.items()},
    }


def compile_usage_cql(
    source: str | None,
    *,
    item_barcode_prefix: str | None = None,
    item_id_validation_regex: str = r"^\d+$",
    language: str = "fr",
    include_ui_metadata: bool = False,
) -> dict[str, Any]:
    """Compile the usage context set into the existing validated report filters."""
    return _compile_parsed_usage_cql(
        parse_cql(source),
        item_barcode_prefix=item_barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
        language=language,
        include_ui_metadata=include_ui_metadata,
    )


def _compile_parsed_usage_cql(
    parsed_query: ParsedCQL | None,
    *,
    item_barcode_prefix: str | None = None,
    item_id_validation_regex: str = r"^\d+$",
    language: str = "fr",
    include_ui_metadata: bool = False,
) -> dict[str, Any]:
    if parsed_query is None:
        return {}
    expression = parsed_query.expression
    if parsed_query.prefixes:
        raise ValueError("CQL prefix assignments are not supported in the usage context")
    alias_lookup = _alias_lookup(language)
    _validate_missing_date_conjunctions(expression, alias_lookup)
    result: dict[str, Any] = {}
    range_values: dict[str, list[float | None]] = {}
    strict_range_bounds: dict[str, dict[str, float | str]] = {}
    acquired_bounds: list[date | None] = [None, None]
    acquired_seen = False
    acquired_exact = False
    singleton_fields: set[str] = set()
    seen_text_groups: dict[str, dict[str, frozenset[str]]] = {}
    exact_range_fields: set[str] = set()
    localized_value_aliases = {
        value_type: localized_cql_values(language, value_type)
        for value_type in ("boolean", "condition", "status")
    }
    value_aliases = {
        field: {
            **aliases,
            **localized_value_aliases.get(field, {}),
        }
        for field, aliases in _CANONICAL_VALUE_ALIASES.items()
    }

    def add_search_any_group(values: list[str], relation: str) -> None:
        result.setdefault("search_any_groups", []).append(
            {
                "relation": relation,
                "values": list(dict.fromkeys(values)),
            }
        )

    groups = _conjuncts(expression, alias_lookup)
    text_condition_values: dict[tuple[str, str], set[frozenset[str]]] = {}
    relation_families = {
        "=": "all",
        "all": "all",
        "any": "any",
        "==": "exact",
        "exact": "exact",
    }
    for group in groups:
        indexes = {alias_lookup.get(term.index.lower()) for term in group}
        relations = {term.relation for term in group}
        if len(indexes) != 1 or len(relations) != 1:
            continue
        field = next(iter(indexes))
        family = relation_families.get(next(iter(relations)))
        if (
            field in _TEXT_FIELDS
            and field != "barcode_constraints"
            and (field == "search" or _FIELD_SPECS_BY_FILTER_FIELD[field].definition.repeatable)
            and family in {"all", "exact"}
            and (field != "search" or next(iter(relations)) == "all")
        ):
            key = (field, family)
            normalizer = normalize_exact_text if family == "exact" else normalize_search_text
            values = frozenset(normalizer(term.value) for term in group)
            text_condition_values.setdefault(key, set()).add(values)
    repeated_text_conditions = {
        key for key, values in text_condition_values.items() if len(values) > 1
    }
    date_or_groups: dict[int, tuple[str, str | None]] = {}
    date_or_fields: set[str] = set()
    for group_index, group in enumerate(groups):
        indexes = {alias_lookup.get(term.index.lower()) for term in group}
        if indexes in (
            {"publication_year", "missing_publication_year"},
            {"acquired", "missing_acquisition_date"},
        ):
            date_field = "publication_year" if "publication_year" in indexes else "acquired"
            missing_field = (
                "missing_publication_year"
                if date_field == "publication_year"
                else "missing_acquisition_date"
            )
            date_or_groups[group_index] = (date_field, missing_field)
            date_or_fields.update(indexes)
        elif (
            len(group) > 1
            and len(indexes) == 1
            and next(iter(indexes))
            in {
                "publication_year",
                "acquired",
            }
        ):
            date_field = next(iter(indexes))
            date_or_groups[group_index] = (date_field, None)
            date_or_fields.add(date_field)

    for group_index, group in enumerate(groups):
        indexes = {alias_lookup.get(term.index.lower()) for term in group}
        if group_index in date_or_groups:
            date_field, missing_field = date_or_groups[group_index]
            if missing_field:
                result.update(
                    _missing_date_or_filters(
                        group,
                        date_field=date_field,
                        missing_field=missing_field,
                        alias_lookup=alias_lookup,
                        boolean_aliases=value_aliases["boolean"],
                    )
                )
            elif date_field == "publication_year":
                if all(_eq(term.relation) for term in group):
                    years = [_number(term.value, date_field) for term in group]
                    if any(not year.is_integer() for year in years):
                        raise ValueError("publication_year requires whole years")
                    result.setdefault("search_field_conditions", []).append(
                        {
                            "field": "publication_year",
                            "relation": "year",
                            "values": list(dict.fromkeys(int(year) for year in years)),
                        }
                    )
                    continue
                (lower, upper), (low_key, high_key) = _numeric_or_interval(group, date_field)
                if lower is None and upper is None:
                    result["only_present_publication_year"] = True
                else:
                    result[low_key], result[high_key] = lower, upper
            else:
                lower, upper = _date_or_interval(group)
                if lower is None and upper is None:
                    result["only_present_acquisition_date"] = True
                else:
                    result["acquired_from"], result["acquired_to"] = lower, upper
            continue
        if indexes & date_or_fields:
            raise ValueError("Repeated date constraints with CQL OR are unsupported")
        canonical_indexes = {alias_lookup.get(term.index.lower()) for term in group}
        if len(canonical_indexes) != 1 or None in canonical_indexes:
            unknown = next(
                (term.index for term in group if term.index.lower() not in alias_lookup),
                group[0].index,
            )
            raise ValueError(f"Unknown CQL field {unknown!r}")
        field = canonical_indexes.pop()
        assert field is not None
        values = [term.value for term in group]

        if field in _TEXT_FIELDS:
            field_spec = _FIELD_SPECS_BY_FILTER_FIELD[field]
            value_alias_field = field_spec.search_key or field
            if value_alias_field in value_aliases:
                aliases = value_aliases[value_alias_field]
                values = [aliases.get(normalize_search_text(value), value) for value in values]
            case_insensitive_facet = _is_case_insensitive_facet_group(group, alias_lookup)
            if any(term.modifiers for term in group) and not case_insensitive_facet:
                raise ValueError(f"CQL relation modifiers are not supported for {group[0].index}")
            relations = {term.relation for term in group}
            family = relation_families.get(next(iter(relations))) if len(relations) == 1 else None
            if (
                family
                and (field, family) in repeated_text_conditions
                and (field != "search" or group[0].relation == "all")
            ):
                if field_spec.definition.normalization == "identifier":
                    values = [normalize_cql_value(group[0].index, value) for value in values]
                result.setdefault("search_field_conditions", []).append(
                    {
                        "field": "*" if field == "search" else field_spec.search_key,
                        "relation": (
                            f"{group[0].relation}/ignorecase"
                            if case_insensitive_facet
                            else group[0].relation
                        ),
                        "values": list(dict.fromkeys(values)),
                    }
                )
                continue
            if case_insensitive_facet:
                facet_values = list(dict.fromkeys(values))
                if field in singleton_fields:
                    if _normalized_facet_values(result[field]) == _normalized_facet_values(
                        facet_values
                    ):
                        continue
                    raise ValueError(
                        f"Repeated CQL constraints for {group[0].index} are unsupported"
                    )
                singleton_fields.add(field)
                result[field] = facet_values
                continue
            if field_spec.definition.normalization == "identifier" and all(
                term.relation in {"=", "==", "exact", "<>", "not_exact"} for term in group
            ):
                values = [normalize_cql_value(group[0].index, value) for value in values]
            if any(term.relation in {"<>", "not_exact"} for term in group):
                if len(group) != 1 or group[0].relation not in {"<>", "not_exact"}:
                    raise ValueError(f"{group[0].index} accepts one not-equal value at a time")
                if values[0] == "__missing__" and field in {
                    *_UI_FACET_LIST_FIELDS,
                    "language",
                    "condition",
                }:
                    result.setdefault("exclude_filters", {}).setdefault(field, []).append(
                        "__missing__"
                    )
                elif field_spec.definition.normalization == "barcode":
                    barcode = _search_item_id(
                        values[0],
                        item_barcode_prefix,
                        item_id_validation_regex,
                        allow_unprefixed=True,
                    )
                    if barcode is None:
                        raise ValueError(f"{group[0].index} <> requires a valid item barcode")
                    result.setdefault("barcode_exclusions", []).append([barcode])
                elif field == "last_inventoried":
                    if values[0] != "__missing__":
                        raise ValueError("bcd.lastInventoried supports only __missing__")
                    result["only_present_last_inventoried_at"] = True
                else:
                    search_field = "*" if field == "search" else field_spec.search_key
                    if search_field not in SEARCH_FIELD_SOURCES and search_field != "*":
                        raise ValueError(f"{group[0].index} does not support not-equal")
                    none_key = (
                        "search_fields_exact_none"
                        if group[0].relation == "not_exact"
                        else "search_fields_none"
                    )
                    result.setdefault(none_key, {}).setdefault(search_field, []).append(values[0])
                continue
            allowed_relations = set(field_spec.relations)
            if any(term.relation not in allowed_relations for term in group):
                raise ValueError(
                    f"{group[0].index} supports " + ", ".join(sorted(allowed_relations))
                )
            if all(term.relation in {"==", "exact"} for term in group):
                if field in _UI_FACET_LIST_FIELDS:
                    facet_values = list(dict.fromkeys(values))
                    if field in singleton_fields:
                        if _normalized_facet_values(result[field]) != _normalized_facet_values(
                            facet_values
                        ):
                            raise ValueError(
                                f"Repeated CQL constraints for {group[0].index} are unsupported"
                            )
                    else:
                        singleton_fields.add(field)
                        result[field] = facet_values
                    if "__missing__" not in facet_values:
                        result.setdefault("search_fields_exact", {})[
                            field_spec.search_key
                        ] = facet_values
                    continue
                if field in {"language", "condition"}:
                    if len(values) != 1:
                        raise ValueError(f"{group[0].index} accepts one value")
                    if field in singleton_fields:
                        if result[field] == values[0]:
                            continue
                        raise ValueError(
                            f"Repeated CQL constraints for {group[0].index} are unsupported"
                        )
                    singleton_fields.add(field)
                    result[field] = values[0]
                    if values[0] != "__missing__":
                        result.setdefault("search_fields_exact", {})[field_spec.search_key] = values
                    continue
            if (
                field != "search"
                and field != "barcode_constraints"
                and field_spec.search_key in SEARCH_FIELD_SOURCES
                and len(relations) == 1
            ):
                relation = next(iter(relations))
                family = {
                    "=": "all",
                    "all": "all",
                    "any": "any",
                    "==": "exact",
                    "exact": "exact",
                }[relation]
                normalizer = normalize_exact_text if family == "exact" else normalize_search_text
                normalized_values = frozenset(normalizer(value) for value in values)
                previous = seen_text_groups.setdefault(field, {}).get(family)
                if previous is not None:
                    if previous == normalized_values:
                        continue
                    if family == "any":
                        grouped = result.setdefault("search_fields_any_groups", [])
                        existing_any_fields = result.get("search_fields_any", {})
                        first_group = existing_any_fields.pop(field_spec.search_key, None)
                        if not existing_any_fields:
                            result.pop("search_fields_any", None)
                        if first_group is not None:
                            grouped.append({field_spec.search_key: first_group})
                        grouped.append({field_spec.search_key: list(dict.fromkeys(values))})
                        seen_text_groups[field][family] = normalized_values
                        continue
                    raise ValueError(
                        f"Repeated CQL constraints for {group[0].index} are unsupported"
                    )
                seen_text_groups[field][family] = normalized_values
            if field == "search" and all(_eq(term.relation) for term in group):
                relations = {term.relation for term in group}
                if "=" in relations and relations != {"="}:
                    raise ValueError("CQL OR cannot mix insensitive and sensitive equality")
                if relations == {"="}:
                    barcodes = [
                        _search_item_id(
                            value,
                            item_barcode_prefix,
                            item_id_validation_regex,
                        )
                        for value in values
                    ]
                    if all(barcode is not None for barcode in barcodes):
                        result.setdefault("barcode_constraints", []).append(barcodes)
                        continue
                    if any(barcode is not None for barcode in barcodes):
                        raise ValueError("CQL OR cannot mix text and item barcode searches")
                    add_search_any_group(values, "=")
                    continue
                add_search_any_group(values, "exact")
                continue
            if field == "barcode_constraints" and any(term.relation == "any" for term in group):
                if not all(term.relation == "any" for term in group):
                    raise ValueError("CQL OR cannot mix any and exact barcode relations")
                values_to_match = [value for phrase in values for value in phrase.split()]
                barcodes = [
                    _search_item_id(
                        value,
                        item_barcode_prefix,
                        item_id_validation_regex,
                        allow_unprefixed=True,
                    )
                    for value in values_to_match
                ]
                if any(barcode is None for barcode in barcodes):
                    raise ValueError(f"{group[0].index} any requires valid item barcodes")
                if len(barcodes) > 10_000:
                    raise ValueError("A barcode search can contain at most 10,000 values")
                result.setdefault("barcode_constraints", []).append(list(dict.fromkeys(barcodes)))
                continue
            if field != "search" and any(term.relation == "any" for term in group):
                if not all(term.relation == "any" for term in group):
                    raise ValueError("CQL OR cannot mix any and exact text relations")
                if (
                    field_spec.search_key is None
                    or field_spec.search_key not in SEARCH_FIELD_SOURCES
                ):
                    raise ValueError(f"{group[0].index} does not support text search")
                search_fields_any = result.setdefault("search_fields_any", {})
                search_fields_any[field_spec.search_key] = list(
                    dict.fromkeys(
                        [
                            *search_fields_any.get(field_spec.search_key, []),
                            *values,
                        ]
                    )
                )
                continue
            if field != "search" and any(term.relation == "all" for term in group):
                if not all(term.relation == "all" for term in group):
                    raise ValueError("CQL OR cannot mix all and other text relations")
                if field_spec.search_key is None:
                    raise ValueError(f"{group[0].index} does not support text search")
                search_fields_all = result.setdefault("search_fields_all", {})
                search_fields_all[field_spec.search_key] = list(
                    dict.fromkeys(
                        [
                            *search_fields_all.get(field_spec.search_key, []),
                            *values,
                        ]
                    )
                )
                continue
            if (
                field == "search"
                and all(term.relation == "all" for term in group)
                and len(group) > 1
            ):
                add_search_any_group(values, "all")
                continue
            if field_spec.search_key in SEARCH_FIELD_SOURCES and all(
                _eq(term.relation) for term in group
            ):
                relations = {term.relation for term in group}
                if "=" in relations and relations != {"="}:
                    raise ValueError("CQL OR cannot mix insensitive and sensitive equality")
                if field == "barcode_constraints" and relations == {"="}:
                    normalized_values = [
                        _search_item_id(
                            value,
                            item_barcode_prefix,
                            item_id_validation_regex,
                            allow_unprefixed=True,
                        )
                        for value in values
                    ]
                    if any(value is None for value in normalized_values):
                        raise ValueError(f"{group[0].index} = requires valid item barcodes")
                    result.setdefault("barcode_constraints", []).append(
                        [value for value in normalized_values if value is not None]
                    )
                    continue
                search_fields = result.setdefault(
                    "search_fields_all" if relations == {"="} else "search_fields_exact",
                    {},
                )
                search_fields[field_spec.search_key] = list(
                    dict.fromkeys(
                        [
                            *search_fields.get(field_spec.search_key, []),
                            *values,
                        ]
                    )
                )
                continue
            if field in singleton_fields and field not in {
                "search",
                "title_search",
                "barcode_constraints",
            }:
                raise ValueError(f"Repeated CQL constraints for {group[0].index} are unsupported")
            singleton_fields.add(field)
            if field in {"search", "title_search"}:
                if field == "search" and len(values) > 1:
                    if all(term.relation == "any" for term in group):
                        add_search_any_group(
                            [token for value in values for token in value.split()],
                            "any",
                        )
                        continue
                    exact_search = all(_eq(term.relation) for term in group)
                    barcodes = [
                        (
                            _search_item_id(
                                value,
                                item_barcode_prefix,
                                item_id_validation_regex,
                            )
                            if exact_search
                            else None
                        )
                        for value in values
                    ]
                    if all(barcode is not None for barcode in barcodes):
                        result.setdefault("barcode_constraints", []).append(barcodes)
                    elif any(barcode is not None for barcode in barcodes):
                        raise ValueError("CQL OR cannot mix text and item barcode searches")
                    else:
                        result["search_any"] = list(
                            dict.fromkeys([*result.get("search_any", []), *values])
                        )
                else:
                    if len(values) != 1:
                        raise ValueError("Text search accepts one phrase")
                    value = values[0]
                    barcode = (
                        _search_item_id(
                            value,
                            item_barcode_prefix,
                            item_id_validation_regex,
                        )
                        if field == "search" and _eq(group[0].relation)
                        else None
                    )
                    if barcode is not None:
                        result.setdefault("barcode_constraints", []).append([barcode])
                    elif field == "search" and group[0].relation == "any":
                        add_search_any_group(value.split(), "any")
                    else:
                        previous = result.get(field, "")
                        result[field] = " ".join(part for part in (previous, value) if part)
            elif field == "barcode_constraints":
                normalized_values = [
                    _search_item_id(
                        value,
                        item_barcode_prefix,
                        item_id_validation_regex,
                        allow_unprefixed=True,
                    )
                    for value in values
                ]
                if any(value is None for value in normalized_values):
                    raise ValueError(f"{group[0].index} requires valid item barcodes")
                result.setdefault("barcode_constraints", []).append(
                    [value for value in normalized_values if value is not None]
                )
            elif field in {"language", "condition"}:
                if len(values) != 1:
                    raise ValueError(f"{group[0].index} accepts one value")
                result[field] = values[0]
            else:
                result[field] = list(dict.fromkeys(values))
            continue

        if field in _RANGE_FIELDS or field == "reader_age":
            if any(term.relation == "<>" for term in group):
                if len(group) != 1 or group[0].relation != "<>":
                    raise ValueError(f"{group[0].index} accepts one not-equal value at a time")
                parsed_value = _number(values[0], field)
                limit = _RANGE_FIELDS[field][2] if field in _RANGE_FIELDS else None
                if limit is not None and parsed_value > limit:
                    raise ValueError(f"{field} is out of range")
                if field == "reader_age":
                    if not parsed_value.is_integer():
                        raise ValueError("reader_age requires whole years")
                    result.setdefault("reader_age_not_equal", []).append(int(parsed_value))
                elif field == "publication_year":
                    result.setdefault("publication_year_not_equal", []).append(parsed_value)
                elif field == "crew_score":
                    result.setdefault("crew_score_not_equal", []).append(parsed_value)
                else:
                    result.setdefault("metric_not_equal", {}).setdefault(field, []).append(
                        parsed_value
                    )
                continue
            if len(group) > 1 and any(not _eq(term.relation) for term in group):
                raise ValueError(f"Do not mix exact values and ranges for {group[0].index}")
            if all(_eq(term.relation) for term in group):
                if field in exact_range_fields or field in range_values:
                    raise ValueError(
                        f"Repeated CQL constraints for {group[0].index} are unsupported"
                    )
                exact_range_fields.add(field)
                parsed = [_number(value, field) for value in values]
                if field == "reader_age":
                    if any(not value.is_integer() for value in parsed):
                        raise ValueError("reader_age requires whole years")
                    result["reader_age"] = sorted({int(value) for value in parsed})
                else:
                    low, high, limit = _RANGE_FIELDS[field]
                    if any(value > limit for value in parsed):
                        raise ValueError(f"{field} is out of range")
                    if len(parsed) != 1:
                        raise ValueError(f"{group[0].index} needs a range operator")
                    range_values[field] = [parsed[0], parsed[0]]
                    low_key, high_key, _ = _RANGE_FIELDS[field]
                    result[low_key], result[high_key] = parsed[0], parsed[0]
                continue
            if field in exact_range_fields:
                raise ValueError(f"Repeated CQL constraints for {group[0].index} are unsupported")
            if field == "reader_age":
                raise ValueError("reader_age supports exact integer values only")
            low_key, high_key, limit = _RANGE_FIELDS[field]
            bounds = range_values.setdefault(field, [None, None])
            for term in group:
                if term.relation == "within":
                    pieces = term.value.split()
                    if len(pieces) != 2:
                        raise ValueError(f"{field} within needs two numbers")
                    lower_value, upper_value = (_number(piece, field) for piece in pieces)
                    if lower_value > limit or upper_value > limit:
                        raise ValueError(f"{field} is out of range")
                    bounds[0] = (
                        max(bounds[0], lower_value) if bounds[0] is not None else lower_value
                    )
                    bounds[1] = (
                        min(bounds[1], upper_value) if bounds[1] is not None else upper_value
                    )
                    continue
                value = _number(term.value, field)
                if value > limit:
                    raise ValueError(f"{field} is out of range")
                if term.relation in {">", ">="}:
                    if field in _INTEGER_RANGE_FIELDS and term.relation == ">":
                        lower = floor(value) + 1
                    else:
                        lower = nextafter(value, float("inf")) if term.relation == ">" else value
                    is_tighter = bounds[0] is None or lower > bounds[0]
                    is_equally_strict = lower == bounds[0] and term.relation == ">"
                    if is_tighter or is_equally_strict:
                        if term.relation == ">" and field in _DECIMAL_RANGE_FIELDS:
                            strict_range_bounds[low_key] = {
                                "relation": ">",
                                "value": value,
                            }
                        else:
                            strict_range_bounds.pop(low_key, None)
                    bounds[0] = max(bounds[0] or 0, lower)
                elif term.relation in {"<", "<="}:
                    if field in _INTEGER_RANGE_FIELDS and term.relation == "<":
                        upper = ceil(value) - 1
                    else:
                        upper = nextafter(value, float("-inf")) if term.relation == "<" else value
                    is_tighter = bounds[1] is None or upper < bounds[1]
                    is_equally_strict = upper == bounds[1] and term.relation == "<"
                    if is_tighter or is_equally_strict:
                        if term.relation == "<" and field in _DECIMAL_RANGE_FIELDS:
                            strict_range_bounds[high_key] = {
                                "relation": "<",
                                "value": value,
                            }
                        else:
                            strict_range_bounds.pop(high_key, None)
                    bounds[1] = min(bounds[1] if bounds[1] is not None else upper, upper)
                else:
                    raise ValueError(f"Unsupported relation {term.relation!r} for {field}")
            if bounds[0] is not None and bounds[1] is not None and bounds[0] > bounds[1]:
                raise ValueError(f"{field} range has a lower bound above its upper bound")
            result[low_key], result[high_key] = bounds
            continue

        if field == "acquired":
            if len(group) == 1 and _eq(group[0].relation):
                if acquired_seen:
                    raise ValueError("Do not mix exact values and ranges for bcd.acquired")
                exact_date = _date(group[0].value)
                acquired_bounds[:] = [exact_date, exact_date]
                acquired_exact = True
            elif len(group) == 1 and group[0].relation == "<>":
                result.setdefault("acquired_not_equal", []).append(_date(values[0]))
            elif acquired_exact:
                raise ValueError("Do not mix exact values and ranges for bcd.acquired")
            elif len(group) == 1 and group[0].relation == "within":
                pieces = values[0].split()
                if len(pieces) != 2:
                    raise ValueError("bcd.acquired within needs two ISO dates")
                lower, upper = _date(pieces[0]), _date(pieces[1])
                acquired_bounds[0] = max(acquired_bounds[0], lower) if acquired_bounds[0] else lower
                acquired_bounds[1] = min(acquired_bounds[1], upper) if acquired_bounds[1] else upper
            else:
                for term in group:
                    value = _date(term.value)
                    if term.relation in {">", ">="}:
                        lower = value + timedelta(days=1) if term.relation == ">" else value
                        acquired_bounds[0] = (
                            max(acquired_bounds[0], lower) if acquired_bounds[0] else lower
                        )
                    elif term.relation in {"<", "<="}:
                        upper = value - timedelta(days=1) if term.relation == "<" else value
                        acquired_bounds[1] = (
                            min(acquired_bounds[1], upper) if acquired_bounds[1] else upper
                        )
                    else:
                        raise ValueError("bcd.acquired supports date comparisons or within")
            acquired_seen = True
            continue

        if field in {
            "missing_publication_year",
            "missing_acquisition_date",
            "missing_last_inventoried",
        }:
            normalized_boolean = value_aliases["boolean"].get(normalize_search_text(values[0]))
            if (
                len(group) != 1
                or group[0].relation not in _TEXT_RELATIONS
                or normalized_boolean is None
            ):
                raise ValueError(f"{group[0].index} expects = or <> true/false")
            targets = {
                "missing_publication_year": "include_missing_publication_year",
                "missing_acquisition_date": "include_missing_acquisition_date",
                "missing_last_inventoried": "only_missing_last_inventoried_at",
            }[field]
            is_missing = (normalized_boolean == "true") != (group[0].relation == "<>")
            target = (
                targets
                if is_missing
                else {
                    "missing_publication_year": "only_present_publication_year",
                    "missing_acquisition_date": "only_present_acquisition_date",
                    "missing_last_inventoried": "only_present_last_inventoried_at",
                }[field]
            )
            result[target] = True
            continue

        if field == "last_inventoried":
            if (
                len(group) != 1
                or group[0].relation
                not in _FIELD_SPECS_BY_FILTER_FIELD["last_inventoried"].relations
                or values[0] != "__missing__"
            ):
                raise ValueError("bcd.lastInventoried supports only __missing__")
            result[
                (
                    "only_missing_last_inventoried_at"
                    if group[0].relation != "<>"
                    else "only_present_last_inventoried_at"
                )
            ] = True
            continue

        raise ValueError(f"Unsupported CQL field {group[0].index!r}")

    if parsed_query.sort_specs:
        if len(parsed_query.sort_specs) != 1:
            raise ValueError("The usage report supports one CQL sort key")
        sort_spec = parsed_query.sort_specs[0]
        sort_index = sort_spec.index.lower()
        sort_by = _SORT_INDEXES.get(sort_index)
        if sort_by is None:
            raise ValueError(f"Unsupported CQL sort index {sort_spec.index!r}")
        sort_directions = {
            modifier.name.lower().split(".")[-1]
            for modifier in sort_spec.modifiers
            if modifier.name.lower().startswith("sort.")
        }
        unsupported_modifiers = [
            modifier.name
            for modifier in sort_spec.modifiers
            if not modifier.name.lower().startswith("sort.")
        ]
        if (
            unsupported_modifiers
            or len(sort_directions) > 1
            or not sort_directions <= {"ascending", "descending"}
        ):
            raise ValueError("CQL sortBy supports only /sort.ascending or /sort.descending")
        result["_cql_sort_by"] = sort_by
        result["_cql_direction"] = "desc" if sort_directions == {"descending"} else "asc"

    if acquired_seen:
        if (
            acquired_bounds[0] is not None
            and acquired_bounds[1] is not None
            and acquired_bounds[0] > acquired_bounds[1]
        ):
            raise ValueError("bcd.acquired range has a lower bound above its upper bound")
        result["acquired_from"], result["acquired_to"] = acquired_bounds
    if include_ui_metadata and strict_range_bounds:
        result["_cql_strict_bounds"] = strict_range_bounds
    return result


def compile_hybrid_usage_cql(
    source: str | None,
    *,
    item_barcode_prefix: str | None = None,
    item_id_validation_regex: str = r"^\d+$",
    language: str = "fr",
    include_ui_metadata: bool = False,
) -> dict[str, Any]:
    """Prepare tolerant input once, then compile it with the Usage adapter."""
    alias_lookup = _alias_lookup(language)
    prepared = prepare_cql_query(
        source,
        known_fields=alias_lookup,
        sort_indexes=_SORT_INDEXES,
        item_barcode_prefix=item_barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
    )
    return _compile_parsed_usage_cql(
        prepared.parsed if prepared else None,
        item_barcode_prefix=item_barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
        language=language,
        include_ui_metadata=include_ui_metadata,
    )
