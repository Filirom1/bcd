"""CQL 1.2 parser adapter shared by the application's query contexts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from threading import local
from typing import TypeAlias

from cql.lexer import CQLLexer, CQLLexerError
from cql.parser import CQLParser12, CQLParserError, CQLSearchClause, CQLTriple

from src.shared.hybrid_search import (
    contains_explicit_cql_clause,
    quoted_mask,
    translate_hybrid_search,
)


@dataclass(frozen=True)
class Modifier:
    name: str
    relation: str | None = None
    value: str | None = None


@dataclass(frozen=True)
class Term:
    index: str
    relation: str
    value: str
    modifiers: tuple[Modifier, ...] = ()


@dataclass(frozen=True)
class Boolean:
    operator: str
    left: "Expression"
    right: "Expression"
    modifiers: tuple[Modifier, ...] = ()


@dataclass(frozen=True)
class SortSpec:
    index: str
    modifiers: tuple[Modifier, ...] = ()


@dataclass(frozen=True)
class ParsedCQL:
    expression: "Expression"
    sort_specs: tuple[SortSpec, ...] = ()
    prefixes: tuple[tuple[str | None, str], ...] = ()


Expression: TypeAlias = Term | Boolean
_THREAD_PARSER = local()
_CQL_RELATION = re.compile(
    r"(?<![\w.])(?P<field>(?:dc|bcd|cql|stats)\.[\w.]+)(?![\w.])\s*"
    r"(?P<relation>==|<>|>=|<=|=|>|<|[a-z]+)",
    re.IGNORECASE,
)
_VALID_CQL_RELATIONS = frozenset(
    {"=", "==", "<>", ">=", "<=", ">", "<", "all", "any", "exact", "within", "adj", "prox"}
)


@dataclass(frozen=True)
class PreparedCQL:
    source: str
    parsed: ParsedCQL
    translated: bool


def _unquoted_field_clauses(source: str):
    quoted = quoted_mask(source)
    return [match for match in _CQL_RELATION.finditer(source) if not quoted[match.start()]]


def _get_parser() -> CQLParser12:
    """Keep each worker thread's PLY lexer/parser isolated from concurrent use."""
    parser = getattr(_THREAD_PARSER, "parser", None)
    if parser is None:
        lexer = CQLLexer()
        lexer.build()
        parser = CQLParser12()
        parser.build(lexer)
        _THREAD_PARSER.parser = parser
    return parser


def _modifiers(values) -> tuple[Modifier, ...]:
    return tuple(
        Modifier(
            name=str(modifier.name),
            relation=modifier.comparitor,
            value=modifier.value,
        )
        for modifier in (values or ())
    )


def _expression(root) -> Expression:
    """Convert the parser's tree without recursing on long boolean chains."""
    converted: dict[int, Expression] = {}
    pending = [(root, False)]
    while pending:
        node, children_done = pending.pop()
        if isinstance(node, CQLSearchClause):
            if node.index is None or node.relation is None:
                raise ValueError("CQL server defaults could not be resolved")
            converted[id(node)] = Term(
                index=str(node.index),
                relation=str(node.relation.comparitor).lower(),
                value=node.term,
                modifiers=_modifiers(node.relation.modifiers),
            )
            continue
        if not isinstance(node, CQLTriple):
            raise ValueError(f"Unsupported CQL expression node {type(node).__name__}")
        if children_done:
            converted[id(node)] = Boolean(
                operator=node.operator.value.lower(),
                left=converted[id(node.left)],
                right=converted[id(node.right)],
                modifiers=_modifiers(node.operator.modifiers),
            )
        else:
            pending.append((node, True))
            pending.append((node.right, False))
            pending.append((node.left, False))
    return converted[id(root)]


def parse_cql(source: str | None) -> ParsedCQL | None:
    """Parse standard CQL 1.2 syntax without interpreting context-specific indexes."""
    if source is not None and len(source) > 100_000:
        raise ValueError("CQL query must be 100000 characters or fewer")
    if not source or not source.strip():
        return None
    try:
        query = _get_parser().parse(source)
        if query is None:
            return None
        query.setServerDefaults()
        root = query.root
        expression = _expression(root)
        sort_specs = tuple(
            SortSpec(index=str(spec.index), modifiers=_modifiers(spec.modifiers))
            for spec in getattr(root, "sortSpecs", ())
        )
        prefixes = tuple((prefix.prefix, prefix.uri) for prefix in getattr(root, "prefixes", ()))
        return ParsedCQL(expression, sort_specs, prefixes)
    except (CQLLexerError, CQLParserError, RecursionError) as exc:
        message = str(exc).strip() or "Invalid CQL query"
        raise ValueError(message) from exc


def prepare_cql_query(
    source: str | None,
    *,
    known_fields,
    sort_indexes=(),
    item_barcode_prefix: str | None = None,
    item_id_validation_regex: str = r"^\d+$",
    barcode_index: str = "bcd.barcode",
    identifier_index: str = "dc.identifier",
) -> PreparedCQL | None:
    """Translate hybrid input and parse it once for all query-context compilers."""
    original = (source or "").strip()
    if not original:
        return None

    fields = {field.lower() for field in known_fields}
    field_clauses = _unquoted_field_clauses(original)
    explicit_field_clauses = []
    for match in field_clauses:
        field = match.group("field")
        relation = match.group("relation").lower()
        if field.lower() not in fields:
            if relation in _VALID_CQL_RELATIONS:
                raise ValueError(f"Unknown CQL field {field!r}")
            continue
        if relation not in _VALID_CQL_RELATIONS:
            raise ValueError(f"Unknown CQL relation {match.group('relation')!r}")
        explicit_field_clauses.append(match)

    explicit = bool(explicit_field_clauses) or contains_explicit_cql_clause(original, known_fields)
    if explicit:
        try:
            parsed = parse_cql(original)
        except ValueError:
            parsed = None
        if parsed is not None:
            unknown = next(
                (
                    term.index
                    for term in _terms(parsed.expression)
                    if term.index.lower() not in fields
                ),
                None,
            )
            if unknown is not None:
                raise ValueError(f"Unknown CQL field {unknown!r}")
            return PreparedCQL(original, parsed, False)

    translated = translate_hybrid_search(
        original,
        known_fields=known_fields,
        sort_indexes=sort_indexes,
        item_barcode_prefix=item_barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
        barcode_index=barcode_index,
        identifier_index=identifier_index,
    )
    try:
        parsed = parse_cql(translated)
    except ValueError as exc:
        raise ValueError("Invalid CQL query") from exc
    if parsed is None:
        raise ValueError("Invalid CQL query")

    terms = _terms(parsed.expression)
    unknown = next((term.index for term in terms if term.index.lower() not in fields), None)
    if unknown is not None:
        raise ValueError(f"Unknown CQL field {unknown!r}")
    if explicit and not (
        any(term.index.lower() == "cql.serverchoice" for term in terms)
        and any(term.index.lower() != "cql.serverchoice" for term in terms)
    ):
        raise ValueError("Invalid CQL query")
    return PreparedCQL(translated, parsed, True)


def _terms(expression: Expression) -> list[Term]:
    pending = [expression]
    terms = []
    while pending:
        node = pending.pop()
        if isinstance(node, Term):
            terms.append(node)
        else:
            pending.extend((node.right, node.left))
    return terms
