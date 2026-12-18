"""Translate tolerant search input into standard CQL expressions."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable

from src.shared.validators import normalize_isbn, validate_isbn

_RELATION_PATTERN = r"(?:==|<>|>=|<=|=|>|<|exact\b|all\b|any\b|within\b)"
_BOOLEAN = re.compile(r"(?<!\S)(AND|OR|NOT|PROX)(?!\S)", re.IGNORECASE)
_UNFIELDED_BOOLEAN = re.compile(r"(?<!\S)(AND|OR|NOT|PROX)(?!\S)")
_FREE_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|(\S+)')
_SORT_SUFFIX = re.compile(
    r"(?:^|\s)(sortBy\s+(?P<index>[\w.]+)(?:/[\w.]+)*)\s*$",
    re.IGNORECASE,
)


def quoted_mask(source: str) -> list[bool]:
    mask = [False] * len(source)
    quoted = False
    escaped = False
    for position, character in enumerate(source):
        if quoted:
            mask[position] = True
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            mask[position] = True
            quoted = True
    return mask


def _has_unquoted_parentheses(source: str) -> bool:
    quoted = quoted_mask(source)
    return any(
        not quoted[position] and character in "()" for position, character in enumerate(source)
    )


def _clause_pattern(fields: Iterable[str]) -> re.Pattern[str] | None:
    names = sorted({field.lower() for field in fields if field}, key=len, reverse=True)
    if not names:
        return None
    field_pattern = "|".join(re.escape(name) for name in names)
    return re.compile(
        rf"(?<![\w.])(?P<field>{field_pattern})\s*"
        rf"(?P<relation>{_RELATION_PATTERN})\s*"
        r'(?P<value>"(?:\\.|[^"\\])*"|[^\s()]+)',
        re.IGNORECASE,
    )


def contains_explicit_cql_clause(source: str, known_fields: Iterable[str]) -> bool:
    pattern = _clause_pattern(known_fields)
    if pattern is None:
        return False
    quoted = quoted_mask(source)
    return any(
        not quoted[match.start()]
        and (
            match.group("value").startswith('"')
            or match.group("value").upper() not in {"AND", "OR", "NOT"}
        )
        for match in pattern.finditer(source)
    )


def _is_barcode(
    token: str,
    prefixes: tuple[str, ...],
    item_id_validation_regex: str,
) -> bool:
    for prefix in sorted(prefixes, key=len, reverse=True):
        if not token.startswith(prefix):
            continue
        item_id = token[len(prefix) :]
        if (
            item_id
            and any(character.isdigit() for character in item_id)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", item_id)
        ):
            return True
    return False


def _free_components(
    source: str,
    *,
    item_barcode_prefix: str | None,
    item_id_validation_regex: str,
    barcode_index: str,
    identifier_index: str,
) -> list[str]:
    prefixes = tuple(dict.fromkeys((item_barcode_prefix or "").split()))
    text_values: list[str] = []
    barcodes: list[str] = []
    isbns: list[str] = []

    for match in _FREE_TOKEN.finditer(source):
        quoted_value, raw_value = match.groups()
        if quoted_value is not None:
            try:
                text_values.append(json.loads(f'"{quoted_value}"'))
            except json.JSONDecodeError:
                text_values.append(quoted_value)
            continue
        if _is_barcode(raw_value, prefixes, item_id_validation_regex):
            barcodes.append(raw_value)
        elif validate_isbn(raw_value):
            isbns.append(f"isbn:{normalize_isbn(raw_value).upper()}")
        else:
            text_values.append(raw_value)

    components = []
    text = " ".join(text_values).strip()
    if text:
        components.append(f"cql.serverChoice all {json.dumps(text, ensure_ascii=False)}")
    unique_barcodes = list(dict.fromkeys(barcodes))
    if unique_barcodes:
        values = " ".join(unique_barcodes)
        components.append(f"{barcode_index} any {json.dumps(values, ensure_ascii=False)}")
    unique_isbns = list(dict.fromkeys(isbns))
    if unique_isbns:
        exact_clauses = [
            f"{identifier_index} exact {json.dumps(isbn, ensure_ascii=False)}"
            for isbn in unique_isbns
        ]
        components.append(
            exact_clauses[0] if len(exact_clauses) == 1 else f"({' OR '.join(exact_clauses)})"
        )
    return components


def _unfielded_boolean_expression(
    source: str,
    *,
    item_barcode_prefix: str | None,
    item_id_validation_regex: str,
    barcode_index: str,
    identifier_index: str,
) -> str | None:
    quoted = quoted_mask(source)
    operators = [
        match
        for match in _UNFIELDED_BOOLEAN.finditer(source)
        if match.group().upper() in {"AND", "OR", "NOT"}
        and not any(quoted[match.start() : match.end()])
    ]
    if not operators:
        return None
    if _has_unquoted_parentheses(source):
        raise ValueError("Parentheses in free-text boolean expressions are not supported")

    segments = []
    start = 0
    for match in operators:
        segments.append(source[start : match.start()].strip())
        start = match.end()
    segments.append(source[start:].strip())
    if any(not segment for segment in segments):
        raise ValueError("Invalid CQL boolean expression")

    operands = [
        _free_components(
            segment,
            item_barcode_prefix=item_barcode_prefix,
            item_id_validation_regex=item_id_validation_regex,
            barcode_index=barcode_index,
            identifier_index=identifier_index,
        )
        for segment in segments
    ]
    if any(not operand for operand in operands):
        raise ValueError("Invalid CQL boolean expression")

    expressions = [
        operand[0] if len(operand) == 1 else f"({' AND '.join(operand)})" for operand in operands
    ]
    parts = [expressions[0]]
    for operator, right in zip(operators, expressions[1:]):
        relation = operator.group().upper()
        if relation == "NOT":
            match = re.fullmatch(
                r'(?P<field>[\w.]+)\s+(?:all|exact|==|=)\s+(?P<value>".*")',
                right,
            )
            if match is None:
                raise ValueError("CQL NOT requires one free-text or identifier value")
            parts.extend(("AND", f'{match.group("field")} <> {match.group("value")}'))
        else:
            parts.extend((relation, right))
    return " ".join(parts)


def translate_hybrid_search(
    source: str,
    *,
    known_fields: Iterable[str],
    sort_indexes: Iterable[str] = (),
    item_barcode_prefix: str | None = None,
    item_id_validation_regex: str = r"^\d+$",
    barcode_index: str = "bcd.barcode",
    identifier_index: str = "dc.identifier",
) -> str:
    """Build CQL for recognized clauses, prefixed barcodes, ISBNs, and free text."""
    original_source = source.strip()
    if not original_source:
        return ""

    sort_clause = ""
    sort_match = _SORT_SUFFIX.search(original_source)
    known_sort_indexes = {index.lower() for index in sort_indexes}
    source = original_source
    if sort_match and sort_match.group("index").lower() in known_sort_indexes:
        sort_clause = sort_match.group(1)
        source = source[: sort_match.start()].rstrip()

    if _has_unquoted_parentheses(source):
        raise ValueError("Parentheses are only supported in valid CQL expressions")

    pattern = _clause_pattern(known_fields)
    quoted = quoted_mask(source)
    clauses = []
    spans = []
    if pattern:
        for match in pattern.finditer(source):
            if quoted[match.start()]:
                continue
            if not match.group("value").startswith('"') and match.group("value").upper() in {
                "AND",
                "OR",
                "NOT",
            }:
                continue
            clauses.append(match.group())
            spans.append(match.span())

    if not clauses:
        boolean_expression = _unfielded_boolean_expression(
            source,
            item_barcode_prefix=item_barcode_prefix,
            item_id_validation_regex=item_id_validation_regex,
            barcode_index=barcode_index,
            identifier_index=identifier_index,
        )
        components = (
            [boolean_expression]
            if boolean_expression is not None
            else _free_components(
                source,
                item_barcode_prefix=item_barcode_prefix,
                item_id_validation_regex=item_id_validation_regex,
                barcode_index=barcode_index,
                identifier_index=identifier_index,
            )
        )
    else:
        remaining = list(source)
        for start, end in spans:
            remaining[start:end] = " " * (end - start)
        residual = "".join(remaining)
        residual_quoted = quoted_mask(residual)
        if any(
            not residual_quoted[position] and character in "()"
            for position, character in enumerate(residual)
        ):
            return _free_search(
                original_source,
                item_barcode_prefix,
                item_id_validation_regex,
                barcode_index,
                identifier_index,
            )

        free_mask = list(residual)
        for match in _BOOLEAN.finditer(residual):
            if any(residual_quoted[match.start() : match.end()]):
                continue
            word = match.group().upper()
            if word in {"OR", "NOT", "PROX"}:
                return _free_search(
                    original_source,
                    item_barcode_prefix,
                    item_id_validation_regex,
                    barcode_index,
                    identifier_index,
                )
            if word == "AND":
                free_mask[match.start() : match.end()] = " " * (match.end() - match.start())
        source_mask = quoted_mask(source)
        if any(
            not source_mask[match.start()]
            and (not source[: match.start()].strip() or not source[match.end() :].strip())
            for match in _BOOLEAN.finditer(source)
        ):
            return _free_search(
                original_source,
                item_barcode_prefix,
                item_id_validation_regex,
                barcode_index,
                identifier_index,
            )
        free_text = "".join(free_mask).strip()
        components = list(clauses)
        if free_text:
            components.extend(
                _free_components(
                    free_text,
                    item_barcode_prefix=item_barcode_prefix,
                    item_id_validation_regex=item_id_validation_regex,
                    barcode_index=barcode_index,
                    identifier_index=identifier_index,
                )
            )

    if not components:
        components = _free_components(
            source,
            item_barcode_prefix=item_barcode_prefix,
            item_id_validation_regex=item_id_validation_regex,
            barcode_index=barcode_index,
            identifier_index=identifier_index,
        )
    expression = " AND ".join(components)
    if sort_clause and expression:
        expression = f"{expression} {sort_clause}"
    return expression


def _free_search(
    source: str,
    item_barcode_prefix: str | None,
    item_id_validation_regex: str,
    barcode_index: str,
    identifier_index: str,
) -> str:
    return " AND ".join(
        _free_components(
            source,
            item_barcode_prefix=item_barcode_prefix,
            item_id_validation_regex=item_id_validation_regex,
            barcode_index=barcode_index,
            identifier_index=identifier_index,
        )
    )
