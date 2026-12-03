"""Contract tests for bounded persisted string fields."""

import pytest
from sqlalchemy import String

from src.bcd_api.core.database import Base
from src.bcd_api.core.exceptions import ValidationError as BCDValidationError
from src.bcd_api.models import (  # noqa: F401 - importing registers model metadata
    BibliographicRecord,
    Borrower,
    CirculationTransaction,
    Class,
    Hold,
    Item,
    SystemSettings,
)
from src.bcd_api.schemas.admin import BulkEditRecordsRequest, MergeItemUpdate
from src.bcd_api.schemas.bibliographic_record import (
    BibliographicRecordCreate,
    BibliographicRecordUpdate,
)
from src.bcd_api.schemas.borrower import BorrowerCreate, BorrowerUpdate
from src.bcd_api.schemas.class_schema import ClassCreate, ClassUpdate
from src.bcd_api.schemas.inventory import BulkUpdateRequest, ItemUpdates, RecordUpdates
from src.bcd_api.schemas.item import ItemCreate, ItemUpdate
from src.bcd_api.schemas.system_settings import SystemSettingsUpdate
from src.bcd_api.services.borrower._validation import full_name
from src.shared.constants import (
    BarcodeType,
    BindingType,
    BorrowerRole,
    CirculationStatus,
    HoldStatus,
    ItemCondition,
    ItemStatus,
    Language,
    TargetAudience,
)
from src.shared.field_constraints import PERSISTED_FIELD_MAX_LENGTHS, persisted_max_length

REQUEST_STRING_FIELDS = [
    (BibliographicRecordCreate, "isbn", "bibliographic_record", "isbn"),
    (BibliographicRecordCreate, "title", "bibliographic_record", "title"),
    (BibliographicRecordCreate, "subtitle", "bibliographic_record", "subtitle"),
    (BibliographicRecordCreate, "publisher", "bibliographic_record", "publisher"),
    (BibliographicRecordCreate, "collection", "bibliographic_record", "collection"),
    (BibliographicRecordCreate, "series_number", "bibliographic_record", "series_number"),
    (BibliographicRecordCreate, "language", "bibliographic_record", "language"),
    (BibliographicRecordCreate, "country_code", "bibliographic_record", "country_code"),
    (BibliographicRecordCreate, "level", "bibliographic_record", "level"),
    (BibliographicRecordCreate, "medium_type", "bibliographic_record", "medium_type"),
    (BibliographicRecordCreate, "dimensions", "bibliographic_record", "dimensions"),
    (BibliographicRecordCreate, "physical_size", "bibliographic_record", "physical_size"),
    (BibliographicRecordCreate, "cover_image", "bibliographic_record", "cover_image"),
    (BibliographicRecordUpdate, "isbn", "bibliographic_record", "isbn"),
    (BibliographicRecordUpdate, "title", "bibliographic_record", "title"),
    (BibliographicRecordUpdate, "subtitle", "bibliographic_record", "subtitle"),
    (BibliographicRecordUpdate, "publisher", "bibliographic_record", "publisher"),
    (BibliographicRecordUpdate, "collection", "bibliographic_record", "collection"),
    (BibliographicRecordUpdate, "series_number", "bibliographic_record", "series_number"),
    (BibliographicRecordUpdate, "language", "bibliographic_record", "language"),
    (BibliographicRecordUpdate, "country_code", "bibliographic_record", "country_code"),
    (BibliographicRecordUpdate, "level", "bibliographic_record", "level"),
    (BibliographicRecordUpdate, "medium_type", "bibliographic_record", "medium_type"),
    (BibliographicRecordUpdate, "dimensions", "bibliographic_record", "dimensions"),
    (BibliographicRecordUpdate, "physical_size", "bibliographic_record", "physical_size"),
    (ItemCreate, "item_id", "item", "item_id"),
    (ItemCreate, "call_number", "item", "call_number"),
    (ItemCreate, "shelf_location", "item", "shelf_location"),
    (ItemCreate, "funding_source", "item", "funding_source"),
    (ItemUpdate, "call_number", "item", "call_number"),
    (ItemUpdate, "shelf_location", "item", "shelf_location"),
    (ItemUpdate, "funding_source", "item", "funding_source"),
    (BorrowerCreate, "borrower_id", "borrower", "borrower_id"),
    (BorrowerCreate, "external_id", "borrower", "external_id"),
    (BorrowerCreate, "first_name", "borrower", "first_name"),
    (BorrowerCreate, "last_name", "borrower", "last_name"),
    (BorrowerCreate, "grade_level", "borrower", "grade_level"),
    (BorrowerCreate, "email", "borrower", "email"),
    (BorrowerCreate, "phone", "borrower", "phone"),
    (BorrowerUpdate, "borrower_id", "borrower", "borrower_id"),
    (BorrowerUpdate, "external_id", "borrower", "external_id"),
    (BorrowerUpdate, "first_name", "borrower", "first_name"),
    (BorrowerUpdate, "last_name", "borrower", "last_name"),
    (BorrowerUpdate, "grade_level", "borrower", "grade_level"),
    (BorrowerUpdate, "email", "borrower", "email"),
    (BorrowerUpdate, "phone", "borrower", "phone"),
    (BorrowerUpdate, "blocked_reason", "borrower", "blocked_reason"),
    (ClassCreate, "name", "class", "name"),
    (ClassCreate, "homeroom_teacher", "class", "homeroom_teacher"),
    (ClassUpdate, "name", "class", "name"),
    (ClassUpdate, "homeroom_teacher", "class", "homeroom_teacher"),
    (SystemSettingsUpdate, "id_validation_regex", "system_settings", "id_validation_regex"),
    (SystemSettingsUpdate, "borrower_barcode_prefix", "system_settings", "borrower_barcode_prefix"),
    (SystemSettingsUpdate, "item_barcode_prefix", "system_settings", "item_barcode_prefix"),
    (SystemSettingsUpdate, "date_format", "system_settings", "date_format"),
    (SystemSettingsUpdate, "academic_year_current", "system_settings", "academic_year_current"),
    (SystemSettingsUpdate, "library_name", "system_settings", "library_name"),
    (SystemSettingsUpdate, "library_code", "system_settings", "library_code"),
    (BulkEditRecordsRequest, "level", "bibliographic_record", "level"),
    (BulkEditRecordsRequest, "language", "bibliographic_record", "language"),
    (BulkEditRecordsRequest, "medium_type", "bibliographic_record", "medium_type"),
    (BulkEditRecordsRequest, "publisher", "bibliographic_record", "publisher"),
    (BulkEditRecordsRequest, "collection", "bibliographic_record", "collection"),
    (MergeItemUpdate, "shelf_location", "item", "shelf_location"),
    (MergeItemUpdate, "call_number", "item", "call_number"),
    (ItemUpdates, "shelf_location", "item", "shelf_location"),
    (ItemUpdates, "call_number", "item", "call_number"),
    (RecordUpdates, "level", "bibliographic_record", "level"),
    (RecordUpdates, "language", "bibliographic_record", "language"),
    (RecordUpdates, "medium_type", "bibliographic_record", "medium_type"),
]


def _schema_max_length(model, field_name):
    schema = model.model_json_schema()
    components = schema.get("$defs", {})

    def walk(node, seen=frozenset()):
        if not isinstance(node, dict):
            return []
        if "$ref" in node:
            ref_name = node["$ref"].rsplit("/", 1)[-1]
            if ref_name in seen:
                return []
            return walk(components.get(ref_name, {}), seen | {ref_name})
        values = [node["maxLength"]] if "maxLength" in node else []
        for key in ("anyOf", "oneOf", "allOf"):
            for branch in node.get(key, []):
                values.extend(walk(branch, seen))
        return values

    return walk(schema.get("properties", {}).get(field_name, {}))


def test_registry_matches_every_bounded_string_column_exactly():
    mapped = {}
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, String) and column.type.length is not None:
                mapped.setdefault(table.name, {})[column.name] = column.type.length

    assert PERSISTED_FIELD_MAX_LENGTHS == mapped


def test_write_schemas_publish_matching_max_length_for_persisted_string_fields():
    for model, field_name, table_name, column_name in REQUEST_STRING_FIELDS:
        assert _schema_max_length(model, field_name) == [
            PERSISTED_FIELD_MAX_LENGTHS[table_name][column_name]
        ], f"{model.__name__}.{field_name} does not match {table_name}.{column_name}"


def test_bulk_item_and_record_update_schemas_reject_overlong_values():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ItemUpdates(shelf_location="x" * 101)
    with pytest.raises(ValidationError):
        RecordUpdates(level="x" * 51)
    with pytest.raises(ValidationError):
        BulkUpdateRequest(item_ids=["x" * 21], item_updates={"call_number": "A"})
    with pytest.raises(ValidationError):
        BulkEditRecordsRequest(record_ids=[1], publisher="x" * 201)


def test_public_openapi_write_operations_reference_bounded_bulk_schemas():
    from src.bcd_api.main import app

    openapi = app.openapi()
    paths = openapi["paths"]
    assert paths["/api/v1/catalog/items"]["post"]["requestBody"]
    assert paths["/api/v1/catalog/items/{item_id}"]["patch"]["requestBody"]
    assert paths["/api/v1/admin/catalog/bulk-edit"]["post"]["requestBody"]
    assert paths["/api/v1/admin/catalog/merge"]["post"]["requestBody"]

    settings_update_schema = openapi["components"]["schemas"]["SettingsUpdate"]
    assert settings_update_schema["properties"]["updates"]["$ref"].endswith("/SystemSettingsUpdate")
    settings_properties = openapi["components"]["schemas"]["SystemSettingsUpdate"]["properties"]
    assert settings_properties["library_name"]["anyOf"][0]["maxLength"] == persisted_max_length(
        "system_settings", "library_name"
    )
    block_reason = paths["/api/v1/borrowers/{borrower_id}/block"]["post"]["parameters"]
    assert next(parameter for parameter in block_reason if parameter["name"] == "reason")["schema"][
        "maxLength"
    ] == persisted_max_length("borrower", "blocked_reason")

    bulk_schema = openapi["components"]["schemas"]["BulkUpdateRequest"]
    assert bulk_schema["properties"]["item_ids"]["items"]["maxLength"] == persisted_max_length(
        "item", "item_id"
    )
    item_updates_schema = bulk_schema["properties"]["item_updates"]["anyOf"][0]
    assert item_updates_schema["$ref"].endswith("/ItemUpdates")
    assert openapi["components"]["schemas"]["ItemUpdates"]["properties"]["call_number"]["anyOf"][0][
        "maxLength"
    ] == persisted_max_length("item", "call_number")


def test_enum_values_fit_their_persisted_string_columns():
    enum_columns = [
        (BindingType, "bibliographic_record", "binding_type"),
        (TargetAudience, "bibliographic_record", "target_audience"),
        (ItemCondition, "item", "condition"),
        (ItemStatus, "item", "status"),
        (BorrowerRole, "borrower", "role"),
        (CirculationStatus, "circulation_transaction", "status"),
        (HoldStatus, "hold", "status"),
        (BarcodeType, "system_settings", "barcode_type"),
        (Language, "system_settings", "language"),
    ]
    for enum_type, table, field in enum_columns:
        assert max(len(value.value) for value in enum_type) <= persisted_max_length(table, field)


def test_generated_borrower_full_name_respects_its_persisted_limit():
    assert len(full_name("a" * 100, "b" * 99)) == 200
    with pytest.raises(BCDValidationError, match="Full borrower name"):
        full_name("a" * 100, "b" * 100)


def test_borrower_openapi_schema_exposes_derived_full_name_constraint():
    maximum = persisted_max_length("borrower", "full_name")
    for model in (BorrowerCreate, BorrowerUpdate):
        schema = model.model_json_schema()
        assert schema["x-bcd-derived-string-constraints"] == [
            {
                "field": "full_name",
                "fields": ["first_name", "last_name"],
                "separator": " ",
                "maxLength": maximum,
            }
        ]
