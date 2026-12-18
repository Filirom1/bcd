"""CQL search context and SQLAlchemy adapter for bibliographic records."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import (
    DateTime,
    Integer,
    String,
    and_,
    case,
    cast,
    column,
    false,
    func,
    literal_column,
    not_,
    or_,
    select,
    table,
    true,
)
from sqlalchemy.orm import Session

from src.bcd_api.core.catalog_search import CATALOG_FTS_TABLE, CATALOG_SEARCH_FIELDS
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.hold import Hold
from src.bcd_api.models.item import Item
from src.bcd_api.services.catalog._validation import (
    item_barcode_prefixes,
    normalize_item_id,
)
from src.bcd_api.services.cql import Boolean, Expression, Term, prepare_cql_query
from src.shared.cql_registry import (
    CqlFieldDefinition,
    get_cql_field,
    localized_cql_fields,
    localized_cql_values,
    normalize_cql_value,
)
from src.shared.text_search import normalize_exact_text, normalize_search_text
from src.shared.validators import validate_id_format


@dataclass(frozen=True)
class CatalogField:
    definition: CqlFieldDefinition
    attribute: Any = None
    json_array: bool = False
    option_field: bool = False
    description_key: str = ""
    scope: str | None = None
    inventory_only: bool = False

    @property
    def index(self) -> str:
        return self.definition.index

    @property
    def value_type(self) -> str:
        return self.definition.type_for("catalog")

    @property
    def relations(self) -> tuple[str, ...]:
        return self.definition.relations_for("catalog")


@dataclass(frozen=True)
class ScopedPredicate:
    scope: str
    predicate: Any


def _catalog_field(
    index: str,
    attribute: Any = None,
    *,
    json_array: bool = False,
    option_field: bool = False,
    description_key: str = "",
    scope: str | None = None,
    inventory_only: bool = False,
) -> CatalogField:
    definition = get_cql_field(index, "catalog")
    if definition.catalog_inventory_only and not inventory_only:
        raise ValueError(f"{index} is only available to inventory searches")
    return CatalogField(
        definition,
        attribute=attribute,
        json_array=json_array,
        option_field=option_field,
        description_key=description_key,
        scope=scope,
        inventory_only=inventory_only,
    )


_FIELDS = (
    _catalog_field("cql.serverChoice", description_key="catalog.cql.fields.serverChoice"),
    _catalog_field(
        "dc.title",
        BibliographicRecord.title,
        option_field=True,
        description_key="catalog.cql.fields.title",
    ),
    _catalog_field(
        "dc.subtitle",
        BibliographicRecord.subtitle,
        option_field=True,
        description_key="catalog.cql.fields.subtitle",
    ),
    _catalog_field(
        "dc.type",
        BibliographicRecord.medium_type,
        option_field=True,
        description_key="catalog.cql.fields.type",
    ),
    _catalog_field(
        "dc.language",
        BibliographicRecord.language,
        option_field=True,
        description_key="catalog.cql.fields.language",
    ),
    _catalog_field(
        "dc.creator",
        BibliographicRecord.authors,
        json_array=True,
        option_field=True,
        description_key="catalog.cql.fields.creator",
    ),
    _catalog_field(
        "dc.identifier",
        BibliographicRecord.isbn,
        option_field=True,
        description_key="catalog.cql.fields.identifier",
    ),
    _catalog_field(
        "dc.contributor",
        BibliographicRecord.illustrators,
        json_array=True,
        option_field=True,
        description_key="catalog.cql.fields.contributor",
    ),
    _catalog_field(
        "dc.publisher",
        BibliographicRecord.publisher,
        option_field=True,
        description_key="catalog.cql.fields.publisher",
    ),
    _catalog_field(
        "dc.subject",
        BibliographicRecord.keywords,
        json_array=True,
        option_field=True,
        description_key="catalog.cql.fields.subject",
    ),
    _catalog_field(
        "dc.description",
        BibliographicRecord.description,
        description_key="catalog.cql.fields.description",
    ),
    _catalog_field(
        "dc.coverage",
        BibliographicRecord.country_code,
        option_field=True,
        description_key="catalog.cql.fields.coverage",
    ),
    _catalog_field(
        "dc.date",
        BibliographicRecord.publication_year,
        option_field=True,
        description_key="catalog.cql.fields.date",
    ),
    _catalog_field(
        "bcd.recordId", BibliographicRecord.id, description_key="catalog.cql.fields.recordId"
    ),
    _catalog_field(
        "bcd.availability",
        option_field=True,
        description_key="catalog.cql.fields.availability",
        scope="availability",
    ),
    _catalog_field(
        "bcd.level",
        BibliographicRecord.level,
        option_field=True,
        description_key="catalog.cql.fields.level",
    ),
    _catalog_field(
        "bcd.status",
        Item.status,
        option_field=True,
        description_key="catalog.cql.fields.status",
        scope="item",
    ),
    _catalog_field(
        "bcd.condition",
        Item.condition,
        option_field=True,
        description_key="catalog.cql.fields.condition",
        scope="item",
    ),
    _catalog_field(
        "bcd.loanable",
        Item.loanable,
        option_field=True,
        description_key="catalog.cql.fields.loanable",
        scope="item",
    ),
    _catalog_field(
        "bcd.shelf",
        Item.shelf_location,
        option_field=True,
        description_key="catalog.cql.fields.shelf",
        scope="item",
    ),
    _catalog_field(
        "bcd.acquired",
        Item.acquisition_date,
        description_key="catalog.cql.fields.acquired",
        scope="item",
    ),
    _catalog_field(
        "bcd.targetAudience",
        BibliographicRecord.target_audience,
        option_field=True,
        description_key="catalog.cql.fields.targetAudience",
    ),
    _catalog_field(
        "bcd.collection",
        BibliographicRecord.collection,
        option_field=True,
        description_key="catalog.cql.fields.collection",
    ),
    _catalog_field(
        "bcd.bindingType",
        BibliographicRecord.binding_type,
        option_field=True,
        description_key="catalog.cql.fields.bindingType",
    ),
    _catalog_field(
        "bcd.deweyNumber",
        BibliographicRecord.dewey_number,
        option_field=True,
        description_key="catalog.cql.fields.deweyNumber",
    ),
    _catalog_field(
        "bcd.dimensions",
        BibliographicRecord.dimensions,
        description_key="catalog.cql.fields.dimensions",
    ),
    _catalog_field(
        "bcd.physicalSize",
        BibliographicRecord.physical_size,
        description_key="catalog.cql.fields.physicalSize",
    ),
    _catalog_field(
        "bcd.seriesNumber",
        BibliographicRecord.series_number,
        description_key="catalog.cql.fields.seriesNumber",
    ),
    _catalog_field(
        "bcd.barcode", Item.item_id, description_key="catalog.cql.fields.barcode", scope="item"
    ),
    _catalog_field(
        "bcd.callNumber", Item.call_number, option_field=True, scope="item", inventory_only=True
    ),
    _catalog_field(
        "bcd.fundingSource",
        Item.funding_source,
        option_field=True,
        scope="item",
        inventory_only=True,
    ),
    _catalog_field(
        "bcd.lastInventoried", Item.last_inventoried_at, scope="item", inventory_only=True
    ),
)
_FIELDS_BY_INDEX = {field.index.lower(): field for field in _FIELDS}


def _localized_fields(language: str | None) -> dict[str, str]:
    return localized_cql_fields(language, "catalog")


def _localized_values(language: str | None) -> dict[str, dict[str, str]]:
    return {
        "bcd.status": localized_cql_values(language, "status"),
        "bcd.condition": localized_cql_values(language, "condition"),
        "bcd.loanable": localized_cql_values(language, "boolean"),
    }


def _alias_lookup(
    language: str | None = "fr", *, item_scope: bool = False
) -> dict[str, CatalogField]:
    result = {
        field.index.lower(): field for field in _FIELDS if item_scope or not field.inventory_only
    }
    for alias, index in _localized_fields(language).items():
        if index.lower() in result:
            result[alias.lower()] = result[index.lower()]
    return result


def catalog_cql_schema(
    barcode_prefix: str | None = ".",
    language: str | None = "fr",
    *,
    item_scope: bool = False,
) -> dict[str, Any]:
    """Return catalog indexes, localized aliases, and configured barcode prefixes."""
    fields = [field for field in _FIELDS if item_scope or not field.inventory_only]
    indexes = {field.index.lower() for field in fields}
    return {
        "indexes": [
            {
                "index": field.index,
                "type": field.value_type,
                "relations": list(field.relations),
                "repeatable": get_cql_field(field.index, "catalog").repeatable,
                "normalization": get_cql_field(field.index, "catalog").normalization,
                "optionField": field.index if field.option_field else None,
                "descriptionKey": field.description_key,
                "sortable": False,
            }
            for field in fields
        ],
        "aliases": {
            alias: index
            for alias, index in _localized_fields(language).items()
            if index.lower() in indexes
        },
        "barcodePrefixes": list(item_barcode_prefixes(barcode_prefix)),
    }


def _register_sqlite_normalizers(db: Session) -> None:
    if db.get_bind().dialect.name != "sqlite":
        return
    raw = db.connection().connection.driver_connection
    raw.create_function(
        "bcd_catalog_search_normalize", 1, normalize_search_text, deterministic=True
    )
    raw.create_function("bcd_catalog_exact_normalize", 1, normalize_exact_text, deterministic=True)


def _normalized_column(column, db: Session):
    text_column = cast(column, String)
    if db.get_bind().dialect.name == "sqlite":
        return func.bcd_catalog_search_normalize(text_column)
    return func.lower(text_column)


def _exact_column(column, db: Session):
    text_column = cast(column, String)
    if db.get_bind().dialect.name == "sqlite":
        return func.bcd_catalog_exact_normalize(text_column)
    return text_column


def _search_terms(value: str, db: Session) -> list[str]:
    if db.get_bind().dialect.name == "sqlite":
        return normalize_search_text(value).split()
    return " ".join(value.casefold().split()).split()


def _json_values(column, db: Session):
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        safe_json = case(
            (func.json_valid(column) == 1, column),
            else_="[]",
        )
        return func.json_each(safe_json).table_valued("key", "value").alias()
    if dialect == "postgresql":
        from sqlalchemy import cast
        from sqlalchemy.dialects.postgresql import JSONB

        return func.jsonb_array_elements_text(cast(column, JSONB)).table_valued("value").alias()
    raise ValueError(f"Catalog CQL JSON search is not supported on {dialect}")


def _like_pattern(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _text_match(attribute, value: str, relation: str, field: CatalogField, db: Session):
    if relation in {"==", "exact"}:
        normalized = normalize_exact_text(value)
        if field.json_array:
            values = _json_values(attribute, db)
            return (
                select(1)
                .select_from(values)
                .where(_exact_column(values.c.value, db) == normalized)
                .exists()
            )
        return _exact_column(attribute, db) == normalized

    terms = _search_terms(value, db)
    if not terms:
        raise ValueError(f"{field.index} needs a non-empty search value")
    quantifier = relation
    if quantifier == "=":
        quantifier = "all"
    if quantifier not in {"all", "any"}:
        raise ValueError(f"{field.index} does not support relation {relation!r}")

    def matches_one_term(column, token: str):
        pattern = _like_pattern(token)
        return _normalized_column(column, db).like(pattern, escape="\\")

    def match_value(column):
        predicates = [matches_one_term(column, token) for token in terms]
        return or_(*predicates) if quantifier == "any" else and_(*predicates)

    if field.json_array:
        values = _json_values(attribute, db)
        return select(1).select_from(values).where(match_value(values.c.value)).exists()
    return match_value(attribute)


def _barcode_values(value: str, relation: str, *, prefix: str | None, validation_regex: str):
    values = value.split() if relation == "any" else [value]
    if relation not in {"=", "==", "exact", "<>", "any"}:
        raise ValueError("bcd.barcode supports exact matches and any")
    prefixes = item_barcode_prefixes(prefix)
    normalized = []
    for item in values:
        if prefixes and not any(
            item.startswith(value) and len(item) > len(value) for value in prefixes
        ):
            raise ValueError("bcd.barcode values must use a configured barcode prefix")
        item_id = normalize_item_id(item, prefix)
        accepted_format = validate_id_format(item_id, validation_regex) or bool(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", item_id)
        )
        if not accepted_format:
            raise ValueError("bcd.barcode requires valid item barcodes")
        normalized.append(item_id)
    return list(dict.fromkeys(normalized))


def _barcode_match(value: str):
    return (
        select(1)
        .select_from(Item)
        .where(
            and_(
                Item.bibliographic_record_id == BibliographicRecord.id,
                Item.item_id == value,
            )
        )
        .exists()
    )


def _scope_exists(value):
    if not isinstance(value, ScopedPredicate):
        return value
    if value.scope in {"item", "availability_item"}:
        model, foreign_key = Item, Item.bibliographic_record_id
    elif value.scope in {"hold", "availability_hold"}:
        model, foreign_key = Hold, Hold.bibliographic_record_id
    else:
        raise ValueError(f"Unsupported catalog CQL scope {value.scope!r}")
    return (
        select(1)
        .select_from(model)
        .where(
            and_(
                foreign_key == BibliographicRecord.id,
                value.predicate,
            )
        )
        .exists()
    )


def _scope_key(scope: str) -> str:
    return "item" if scope == "availability_item" else scope


def _flatten_conjunction(node: Expression) -> list[Expression]:
    pending = [node]
    expressions = []
    while pending:
        current = pending.pop()
        if isinstance(current, Boolean) and current.operator == "and" and not current.modifiers:
            pending.extend((current.right, current.left))
        else:
            expressions.append(current)
    return expressions


def _combine_scoped_and(values: list[Any]):
    scoped: dict[str, list[Any]] = {}
    unscoped = []
    for value in values:
        if isinstance(value, ScopedPredicate):
            scoped.setdefault(_scope_key(value.scope), []).append(value.predicate)
        else:
            unscoped.append(value)

    combined_scopes = [
        ScopedPredicate(scope, and_(*predicates)) for scope, predicates in scoped.items()
    ]
    if not unscoped and len(combined_scopes) == 1:
        return combined_scopes[0]
    predicates = [*(_scope_exists(value) for value in combined_scopes), *unscoped]
    return and_(*predicates)


def _server_choice(value: str, relation: str, db: Session, *, item_scope: bool = False):
    terms = _search_terms(value, db)
    searchable_fields = [
        field for field in _FIELDS if getattr(field.attribute, "key", None) in CATALOG_SEARCH_FIELDS
    ]
    item_fields = [
        field
        for field in _FIELDS
        if field.index.lower() == "bcd.barcode"
        or (item_scope and field.scope == "item" and field.value_type == "text")
    ]
    searchable_fields.extend(item_fields)

    def field_match(field: CatalogField, search_value: str, search_relation: str):
        match = _text_match(field.attribute, search_value, search_relation, field, db)
        if field.scope == "item" and not item_scope:
            return _scope_exists(ScopedPredicate("item", match))
        return match

    if relation in {"==", "exact"}:
        return or_(*(field_match(field, value, relation) for field in searchable_fields))
    if relation not in {"=", "all", "any"}:
        raise ValueError("cql.serverChoice supports =, ==, exact, all, and any")
    quantifier = "any" if relation == "any" else "all"
    if not terms:
        raise ValueError("cql.serverChoice needs a non-empty search value")
    indexed_fields = [
        field
        for field in searchable_fields
        if getattr(field.attribute, "key", None) in CATALOG_SEARCH_FIELDS
    ]
    fallback_fields = [field for field in searchable_fields if field not in indexed_fields]
    use_fts = db.get_bind().dialect.name == "sqlite"
    fts = table(CATALOG_FTS_TABLE, column("rowid", Integer))
    term_matches = []
    for token in terms:
        field_matches = []
        for field in fallback_fields:
            field_matches.append(field_match(field, token, "any"))
        if use_fts and len(token) >= 3:
            fts_query = '"' + token.replace('"', '""') + '"'
            field_matches.append(
                BibliographicRecord.id.in_(
                    select(fts.c.rowid).where(literal_column(CATALOG_FTS_TABLE).match(fts_query))
                )
            )
        else:
            field_matches.extend(field_match(field, token, "any") for field in indexed_fields)
        term_matches.append(or_(*field_matches))
    return or_(*term_matches) if quantifier == "any" else and_(*term_matches)


def _term_predicate(
    term: Term,
    field: CatalogField,
    *,
    db: Session,
    barcode_prefix: str | None,
    item_id_validation_regex: str,
    value_aliases: dict[str, dict[str, str]],
    item_scope: bool = False,
):
    if term.modifiers:
        raise ValueError(f"CQL relation modifiers are not supported for {term.index}")
    relation = term.relation.lower()
    value = term.value
    aliases = value_aliases.get(field.index.lower(), {})
    value = aliases.get(normalize_search_text(value), value)
    if field.definition.normalization == "identifier" and relation in {
        "=",
        "==",
        "exact",
        "<>",
    }:
        value = normalize_cql_value(field.index, value)
    if relation not in field.relations:
        raise ValueError(f"{field.index} supports " + ", ".join(sorted(field.relations)))

    if field.index.lower() == "cql.serverchoice":
        if relation == "<>":
            positive = _server_choice(value, "=", db, item_scope=item_scope)
            return not_(func.coalesce(positive, false()))
        return _server_choice(value, relation, db, item_scope=item_scope)

    if field.definition.normalization == "barcode":
        values = _barcode_values(
            value,
            relation,
            prefix=barcode_prefix,
            validation_regex=item_id_validation_regex,
        )
        if relation == "<>":
            positive = Item.item_id.in_(values) if item_scope else _barcode_match(values[0])
            return not_(func.coalesce(positive, false()))
        predicate = Item.item_id.in_(values)
        return predicate if item_scope else ScopedPredicate("item", predicate)

    if field.scope == "availability":
        availability = value.strip().casefold()
        if availability == "available":
            predicate = Item.status == "available"
            return predicate if item_scope else ScopedPredicate("availability_item", predicate)
        if availability == "borrowed":
            predicate = Item.status == "on_loan"
            return predicate if item_scope else ScopedPredicate("availability_item", predicate)
        if availability == "reserved":
            return ScopedPredicate("availability_hold", Hold.status.in_(("waiting", "ready")))
        raise ValueError(f"{field.index} expects available, borrowed, or reserved")

    if field.value_type == "number":
        column = field.attribute
        if relation == "any":
            values = value.split()
            try:
                numbers = list(dict.fromkeys(int(item) for item in values))
            except ValueError as exc:
                raise ValueError(f"{field.index} any requires whole numbers") from exc
            if not numbers:
                raise ValueError(f"{field.index} any requires at least one number")
            return column.in_(numbers)
        if relation == "within":
            bounds = value.split()
            if len(bounds) != 2:
                raise ValueError(f"{field.index} within needs two whole numbers")
            try:
                lower, upper = (int(bound) for bound in bounds)
            except ValueError as exc:
                raise ValueError(f"{field.index} within needs two whole numbers") from exc
            if lower > upper:
                raise ValueError(f"{field.index} range has a lower bound above its upper bound")
            predicate = and_(column >= lower, column <= upper)
            return (
                ScopedPredicate(field.scope, predicate)
                if field.scope and not item_scope
                else predicate
            )
        try:
            number = int(value)
        except ValueError as exc:
            raise ValueError(f"{field.index} requires a whole number") from exc
        operators = {
            "=": column == number,
            "==": column == number,
            "exact": column == number,
            "<>": not_(func.coalesce(column == number, false())),
            ">": column > number,
            ">=": column >= number,
            "<": column < number,
            "<=": column <= number,
        }
        predicate = operators[relation]
        return (
            ScopedPredicate(field.scope, predicate) if field.scope and not item_scope else predicate
        )

    if field.value_type == "date":
        try:
            parsed_date = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{field.index} requires a date in YYYY-MM-DD format") from exc
        column = field.attribute
        if isinstance(column.type, DateTime):
            start = datetime.combine(parsed_date, time.min)
            end = start + timedelta(days=1)
            day_match = and_(column >= start, column < end)
            operators = {
                "=": day_match,
                "==": day_match,
                "exact": day_match,
                "<>": not_(func.coalesce(day_match, false())),
                ">": column >= end,
                ">=": column >= start,
                "<": column < start,
                "<=": column < end,
            }
            predicate = operators[relation]
            return (
                ScopedPredicate(field.scope, predicate)
                if field.scope and not item_scope
                else predicate
            )
        operators = {
            "=": column == parsed_date,
            "==": column == parsed_date,
            "exact": column == parsed_date,
            "<>": not_(func.coalesce(column == parsed_date, false())),
            ">": column > parsed_date,
            ">=": column >= parsed_date,
            "<": column < parsed_date,
            "<=": column <= parsed_date,
        }
        predicate = operators[relation]
        return (
            ScopedPredicate(field.scope, predicate) if field.scope and not item_scope else predicate
        )

    if field.value_type == "boolean":
        normalized_value = value.casefold()
        if normalized_value not in {"true", "false"}:
            raise ValueError(f"{field.index} expects true or false")
        predicate = field.attribute.is_(normalized_value == "true")
        if relation == "<>":
            predicate = not_(func.coalesce(predicate, false()))
        return (
            ScopedPredicate(field.scope, predicate) if field.scope and not item_scope else predicate
        )

    if (
        field.index.lower() == "bcd.condition"
        and value == "__missing__"
        and relation in {"=", "==", "exact"}
    ):
        predicate = or_(field.attribute.is_(None), field.attribute == "")
        return (
            ScopedPredicate(field.scope, predicate) if field.scope and not item_scope else predicate
        )

    if relation == "<>":
        positive = _text_match(field.attribute, value, "=", field, db)
        predicate = not_(func.coalesce(positive, false()))
    else:
        predicate = _text_match(field.attribute, value, relation, field, db)
    return ScopedPredicate(field.scope, predicate) if field.scope and not item_scope else predicate


def _compile_expression(
    root: Expression,
    *,
    db: Session,
    aliases: dict[str, CatalogField],
    barcode_prefix: str | None,
    item_id_validation_regex: str,
    value_aliases: dict[str, dict[str, str]],
    item_scope: bool = False,
):
    compiled = {}
    conjunctions: dict[int, list[Expression]] = {}
    pending = [(root, False)]
    while pending:
        node, children_done = pending.pop()
        if isinstance(node, Term):
            field = aliases.get(node.index.lower())
            if field is None:
                raise ValueError(f"Unknown CQL field {node.index!r}")
            compiled[id(node)] = _term_predicate(
                node,
                field,
                db=db,
                barcode_prefix=barcode_prefix,
                item_id_validation_regex=item_id_validation_regex,
                value_aliases=value_aliases,
                item_scope=item_scope,
            )
            continue
        if node.modifiers:
            raise ValueError("CQL boolean modifiers are not supported")
        if not children_done:
            if node.operator == "and":
                components = _flatten_conjunction(node)
                if len(components) > 2:
                    conjunctions[id(node)] = components
                pending.append((node, True))
                pending.extend((component, False) for component in reversed(components))
                continue
            pending.append((node, True))
            pending.append((node.right, False))
            pending.append((node.left, False))
            continue
        if node.operator == "and":
            components = conjunctions.get(id(node), [node.left, node.right])
            values = [compiled[id(component)] for component in components]
            compiled[id(node)] = _combine_scoped_and(values)
            continue
        left, right = compiled[id(node.left)], compiled[id(node.right)]
        same_scope = (
            isinstance(left, ScopedPredicate)
            and isinstance(right, ScopedPredicate)
            and _scope_key(left.scope) == _scope_key(right.scope)
        )
        scope = _scope_key(left.scope) if same_scope else None
        if same_scope:
            left, right = left.predicate, right.predicate
        else:
            left, right = _scope_exists(left), _scope_exists(right)
        if node.operator == "or":
            predicate = or_(left, right)
        elif node.operator == "not":
            predicate = and_(left, not_(func.coalesce(right, false())))
        else:
            raise ValueError(f"CQL operator {node.operator.upper()} is not supported")
        compiled[id(node)] = ScopedPredicate(scope, predicate) if same_scope else predicate
    return _scope_exists(compiled[id(root)])


def compile_catalog_cql(
    source: str | None,
    *,
    db: Session,
    barcode_prefix: str | None = ".",
    item_id_validation_regex: str = r"^\d+$",
    language: str | None = "fr",
    item_scope: bool = False,
):
    """Compile explicit CQL or tolerant text into a notice-scoped SQL predicate."""
    aliases = _alias_lookup(language, item_scope=item_scope)
    prepared = prepare_cql_query(
        source,
        known_fields=aliases,
        item_barcode_prefix=barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
    )
    if prepared is None:
        return None
    parsed = prepared.parsed

    if parsed.prefixes:
        raise ValueError("CQL prefix assignments are not supported in the catalog")
    if parsed.sort_specs:
        raise ValueError("CQL sortBy is not supported in the catalog search")
    _register_sqlite_normalizers(db)
    return _compile_expression(
        parsed.expression,
        db=db,
        aliases=aliases,
        barcode_prefix=barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
        value_aliases=_localized_values(language),
        item_scope=item_scope,
    )


def catalog_cql_values(
    db: Session,
    index: str,
    search: str = "",
    language: str | None = "fr",
    cql: str | None = None,
    barcode_prefix: str | None = ".",
    item_id_validation_regex: str = r"^\d+$",
    item_scope: bool = False,
) -> list[dict[str, str]]:
    """Return bounded value suggestions for supported catalog fields."""
    field = _alias_lookup(language, item_scope=item_scope).get(index.lower())
    if field is None:
        raise ValueError(f"Unknown CQL field {index!r}")
    if field.scope == "availability":
        search_value = search.casefold().strip()
        return [
            {"key": value, "label": value}
            for value in ("available", "borrowed", "reserved")
            if search_value in value
        ]
    if not field.option_field or field.attribute is None:
        raise ValueError(f"{field.index} does not provide value suggestions")
    context_predicate = compile_catalog_cql(
        cql,
        db=db,
        barcode_prefix=barcode_prefix,
        item_id_validation_regex=item_id_validation_regex,
        language=language,
        item_scope=item_scope,
    )
    sqlite = db.get_bind().dialect.name == "sqlite"
    search_value = normalize_search_text(search) if sqlite else " ".join(search.casefold().split())
    if search_value:
        search_value = search_value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        search_pattern = f"%{search_value}%"
    if field.json_array:
        values = _json_values(field.attribute, db)
        filters = [values.c.value.is_not(None), values.c.value != ""]
        if search_value:
            if sqlite:
                _register_sqlite_normalizers(db)
                search_column = func.bcd_catalog_search_normalize(cast(values.c.value, String))
            else:
                search_column = func.lower(cast(values.c.value, String))
            filters.append(search_column.like(search_pattern, escape="\\"))
        statement = select(values.c.value)
        if item_scope:
            statement = statement.select_from(Item).join(
                BibliographicRecord,
                Item.bibliographic_record_id == BibliographicRecord.id,
            )
        else:
            statement = statement.select_from(BibliographicRecord)
        statement = statement.join(values, true()).where(*filters)
        if context_predicate is not None:
            statement = statement.where(context_predicate)
        rows = db.execute(statement.distinct().order_by(values.c.value).limit(50)).all()
    else:
        filters = [field.attribute.is_not(None)]
        if field.value_type == "text":
            filters.append(field.attribute != "")
        if search_value:
            if sqlite:
                _register_sqlite_normalizers(db)
                search_column = func.bcd_catalog_search_normalize(cast(field.attribute, String))
            else:
                search_column = func.lower(cast(field.attribute, String))
            filters.append(search_column.like(search_pattern, escape="\\"))
        if item_scope or field.scope == "item":
            query = (
                db.query(field.attribute)
                .select_from(Item)
                .join(
                    BibliographicRecord,
                    Item.bibliographic_record_id == BibliographicRecord.id,
                )
            )
        else:
            query = db.query(field.attribute).select_from(BibliographicRecord)
        query = query.filter(*filters)
        if context_predicate is not None:
            query = query.filter(context_predicate)
        rows = query.distinct().order_by(field.attribute).limit(50).all()
    return [
        {"key": str(row[0]), "label": str(row[0])}
        for row in rows
        if row[0] is not None and str(row[0]).strip()
    ]
