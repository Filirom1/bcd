"""CQL search context for inventory item searches."""

from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from ...models.system_settings import SystemSettings
from ..catalog.cql import catalog_cql_schema, catalog_cql_values, compile_catalog_cql


def _settings(db: Session) -> SystemSettings | None:
    return db.query(SystemSettings).first()


def inventory_cql_schema(db: Session) -> dict[str, Any]:
    """Return the catalog CQL indexes configured for item-level inventory search."""
    settings = _settings(db)
    return catalog_cql_schema(
        settings.item_barcode_prefix if settings else ".",
        settings.language if settings else "fr",
        item_scope=True,
    )


def compile_inventory_cql(source: str | None, db: Session) -> ColumnElement[bool] | None:
    """Compile catalog CQL so copy-level predicates constrain the searched item row."""
    settings = _settings(db)
    return compile_catalog_cql(
        source,
        db=db,
        barcode_prefix=settings.item_barcode_prefix if settings else ".",
        item_id_validation_regex=settings.id_validation_regex if settings else r"^\d{1,6}$",
        language=settings.language if settings else "fr",
        item_scope=True,
    )


def inventory_cql_values(
    db: Session,
    index: str,
    search: str = "",
    cql: str | None = None,
) -> list[dict[str, str]]:
    """Return CQL autocomplete values constrained to matching inventory items."""
    settings = _settings(db)
    return catalog_cql_values(
        db=db,
        index=index,
        search=search,
        language=settings.language if settings else "fr",
        cql=cql,
        barcode_prefix=settings.item_barcode_prefix if settings else ".",
        item_id_validation_regex=settings.id_validation_regex if settings else r"^\d{1,6}$",
        item_scope=True,
    )
