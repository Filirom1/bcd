"""Canonical maximum lengths for persisted SQLAlchemy ``String`` columns.

Request schemas and ORM column declarations import these values so the API's
OpenAPI document cannot drift from the database's bounded string fields.
"""

from types import MappingProxyType

PERSISTED_FIELD_MAX_LENGTHS = MappingProxyType(
    {
        "bibliographic_record": MappingProxyType(
            {
                "isbn": 22,
                "cover_image": 50,
                "title": 500,
                "subtitle": 500,
                "publisher": 200,
                "collection": 200,
                "series_number": 50,
                "language": 10,
                "country_code": 5,
                "binding_type": 20,
                "level": 50,
                "medium_type": 50,
                "target_audience": 20,
                "dimensions": 50,
                "physical_size": 100,
            }
        ),
        "item": MappingProxyType(
            {
                "item_id": 20,
                "call_number": 50,
                "shelf_location": 100,
                "condition": 20,
                "status": 20,
                "funding_source": 100,
            }
        ),
        "borrower": MappingProxyType(
            {
                "borrower_id": 20,
                "external_id": 100,
                "first_name": 100,
                "last_name": 100,
                "full_name": 200,
                "role": 20,
                "grade_level": 20,
                "blocked_reason": 200,
                "email": 100,
                "phone": 20,
            }
        ),
        "class": MappingProxyType({"name": 50, "homeroom_teacher": 100}),
        "circulation_transaction": MappingProxyType(
            {"status": 20, "checked_out_by": 100, "returned_by": 100}
        ),
        "hold": MappingProxyType({"status": 20, "notification_method": 20, "created_by": 100}),
        "system_settings": MappingProxyType(
            {
                "id_format": 20,
                "id_validation_regex": 200,
                "barcode_type": 20,
                "borrower_barcode_prefix": 10,
                "item_barcode_prefix": 255,
                "language": 5,
                "date_format": 20,
                "academic_year_current": 9,
                "library_name": 200,
                "library_code": 50,
            }
        ),
    }
)


def persisted_max_length(table_name: str, field_name: str) -> int:
    """Return a persisted field's maximum length, failing loudly if unknown."""
    try:
        return PERSISTED_FIELD_MAX_LENGTHS[table_name][field_name]
    except KeyError as exc:
        raise KeyError(
            f"No persisted string length registered for {table_name}.{field_name}"
        ) from exc
