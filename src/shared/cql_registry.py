"""Canonical metadata for CQL indexes exposed by BCD query contexts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from types import MappingProxyType
from typing import Mapping

from src.shared.validators import normalize_catalog_identifier

EQUALITY_RELATIONS = ("=", "==", "exact", "<>")
CATALOG_TEXT_RELATIONS = (*EQUALITY_RELATIONS, "all", "any")
CATALOG_NUMBER_RELATIONS = (*EQUALITY_RELATIONS, ">", ">=", "<", "<=", "within")
CATALOG_DATE_RELATIONS = (*EQUALITY_RELATIONS, ">", ">=", "<", "<=")
CATALOG_BOOLEAN_RELATIONS = EQUALITY_RELATIONS
USAGE_TEXT_RELATIONS = (*EQUALITY_RELATIONS, "all", "any")
USAGE_NUMBER_RELATIONS = (*EQUALITY_RELATIONS, ">", ">=", "<", "<=", "within")


@dataclass(frozen=True)
class CqlFieldDefinition:
    index: str
    value_types: Mapping[str, str]
    relations: Mapping[str, tuple[str, ...]]
    repeatable: bool = False
    normalization: str | None = None
    catalog_inventory_only: bool = False

    def type_for(self, context: str) -> str:
        try:
            return self.value_types[context]
        except KeyError as exc:
            raise KeyError(f"{self.index} is not available in the {context} CQL context") from exc

    def relations_for(self, context: str) -> tuple[str, ...]:
        try:
            return self.relations[context]
        except KeyError as exc:
            raise KeyError(f"{self.index} is not available in the {context} CQL context") from exc


def _field(
    index: str,
    catalog_type: str | None = None,
    usage_type: str | None = None,
    *,
    catalog_relations: tuple[str, ...] | None = None,
    usage_relations: tuple[str, ...] | None = None,
    repeatable: bool = False,
    normalization: str | None = None,
    catalog_inventory_only: bool = False,
) -> CqlFieldDefinition:
    value_types = {
        context: value_type
        for context, value_type in (("catalog", catalog_type), ("usage", usage_type))
        if value_type
    }

    def default_relations(context: str, value_type: str) -> tuple[str, ...]:
        if value_type == "number":
            return CATALOG_NUMBER_RELATIONS if context == "catalog" else USAGE_NUMBER_RELATIONS
        if value_type == "date":
            return CATALOG_DATE_RELATIONS if context == "catalog" else USAGE_NUMBER_RELATIONS
        if value_type == "boolean":
            return CATALOG_BOOLEAN_RELATIONS
        return CATALOG_TEXT_RELATIONS if context == "catalog" else USAGE_TEXT_RELATIONS

    relations = {
        context: overrides or default_relations(context, value_type)
        for context, value_type, overrides in (
            ("catalog", catalog_type, catalog_relations),
            ("usage", usage_type, usage_relations),
        )
        if value_type
    }
    return CqlFieldDefinition(
        index=index,
        value_types=MappingProxyType(value_types),
        relations=MappingProxyType(relations),
        repeatable=repeatable,
        normalization=normalization,
        catalog_inventory_only=catalog_inventory_only,
    )


_DEFINITIONS = (
    _field("cql.serverChoice", "text", "text"),
    _field("dc.title", "text", "text"),
    _field("dc.subtitle", "text", "text"),
    _field("dc.type", "text", "text"),
    _field("dc.language", "text", "text"),
    _field("dc.creator", "text", "text", repeatable=True),
    _field("dc.identifier", "text", "text", normalization="identifier"),
    _field("dc.contributor", "text", "text", repeatable=True),
    _field("dc.publisher", "text", "text"),
    _field("dc.subject", "text", "text", repeatable=True),
    _field("dc.description", "text", "text"),
    _field("dc.coverage", "text", "text"),
    _field("dc.date", "number", "number"),
    _field("bcd.recordId", "number", catalog_relations=(*CATALOG_NUMBER_RELATIONS, "any")),
    _field(
        "bcd.availability",
        "text",
        catalog_relations=("=", "==", "exact"),
    ),
    _field("bcd.level", "text", "text"),
    _field("bcd.status", "text", "text"),
    _field("bcd.condition", "text", "text"),
    _field("bcd.loanable", "boolean"),
    _field("bcd.shelf", "text", "text"),
    _field("bcd.acquired", "date", "date"),
    _field("bcd.targetAudience", "text", "text"),
    _field("bcd.collection", "text", "text"),
    _field("bcd.bindingType", "text", "text"),
    _field("bcd.deweyNumber", "text", "text"),
    _field("bcd.dimensions", "text", "text"),
    _field("bcd.physicalSize", "text", "text"),
    _field("bcd.seriesNumber", "text", "text"),
    _field(
        "bcd.barcode",
        "text",
        "text",
        catalog_relations=(*CATALOG_TEXT_RELATIONS[:-2], "any"),
        normalization="barcode",
        repeatable=True,
    ),
    _field(
        "bcd.callNumber",
        "text",
        "text",
        catalog_inventory_only=True,
    ),
    _field(
        "bcd.fundingSource",
        "text",
        "text",
        catalog_inventory_only=True,
    ),
    _field(
        "bcd.lastInventoried",
        "date",
        "text",
        catalog_inventory_only=True,
        usage_relations=EQUALITY_RELATIONS,
    ),
    _field("bcd.readerAge", usage_type="number", usage_relations=EQUALITY_RELATIONS),
    _field("bcd.crewScore", usage_type="number"),
    _field("bcd.missingPublicationYear", usage_type="boolean"),
    _field("bcd.missingAcquisitionDate", usage_type="boolean"),
    _field("bcd.missingLastInventoried", usage_type="boolean"),
    _field("stats.copyCount", usage_type="number"),
    _field("stats.loanCount", usage_type="number"),
    _field("stats.loanCount730d", usage_type="number"),
    _field("stats.loanCountAll", usage_type="number"),
    _field("stats.rotation", usage_type="number"),
    _field("stats.rotation730d", usage_type="number"),
    _field("stats.loanShare", usage_type="number"),
    _field("stats.holdingsShare", usage_type="number"),
    _field("stats.inactiveProportion", usage_type="number"),
)

CQL_FIELDS: Mapping[str, CqlFieldDefinition] = MappingProxyType(
    {field.index.lower(): field for field in _DEFINITIONS}
)


def get_cql_field(index: str, context: str) -> CqlFieldDefinition:
    """Get a canonical field definition by CQL index and context."""
    field = CQL_FIELDS.get(index.lower())
    if field is None or context not in field.value_types:
        raise KeyError(f"Unknown CQL field {index!r} in the {context} context")
    return field


@lru_cache(maxsize=1)
def cql_locale_data() -> dict:
    """Load localized field and value aliases from the shared locale resource."""
    try:
        package_resources = files("src.shared")
    except ModuleNotFoundError:
        package_resources = files("shared")
    with package_resources.joinpath("cql_locales.json").open(encoding="utf-8") as file:
        return json.load(file)


def localized_cql_fields(language: str | None, context: str) -> dict[str, str]:
    """Return aliases that resolve to an index available in the query context."""
    language_code = (language or "fr").lower().replace("_", "-").split("-", 1)[0]
    locales = cql_locale_data()
    localized = locales.get(language_code, locales.get("fr", {}))
    result = {}
    for alias, index in localized.get("fields", {}).items():
        field = CQL_FIELDS.get(index.lower())
        if field and context in field.value_types:
            result[alias] = field.index
    return result


def localized_cql_values(language: str | None, value_type: str) -> dict[str, str]:
    """Return canonical aliases for one localized CQL value type."""
    language_code = (language or "fr").lower().replace("_", "-").split("-", 1)[0]
    locales = cql_locale_data()
    localized = locales.get(language_code, locales.get("fr", {}))
    return dict(localized.get("values", {}).get(value_type, {}))


def normalize_cql_value(index: str, value: str) -> str:
    """Apply the normalization declared by the canonical CQL field registry."""
    definition = CQL_FIELDS.get(index.lower())
    if definition is None:
        raise KeyError(f"Unknown CQL field {index!r}")
    if definition.normalization == "identifier":
        return normalize_catalog_identifier(value)
    return value
