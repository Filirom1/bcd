from src.bcd_api.services.catalog.cql import catalog_cql_schema
from src.bcd_api.services.report.usage.cql import usage_cql_schema
from src.shared.cql_registry import get_cql_field


def test_context_schemas_are_derived_from_the_shared_registry():
    schemas = {
        "catalog": catalog_cql_schema(item_scope=True),
        "usage": usage_cql_schema(),
    }

    for context, schema in schemas.items():
        for exposed in schema["indexes"]:
            definition = get_cql_field(exposed["index"], context)
            assert exposed["type"] == definition.type_for(context)
            assert exposed["relations"] == list(definition.relations_for(context))
            assert exposed["repeatable"] is definition.repeatable
            assert exposed["normalization"] == definition.normalization
        assert all(get_cql_field(index, context) for index in schema["aliases"].values())


def test_registry_marks_repeated_and_normalized_fields():
    assert get_cql_field("dc.subject", "catalog").repeatable
    assert get_cql_field("dc.creator", "usage").repeatable
    assert not get_cql_field("bcd.shelf", "usage").repeatable
    assert get_cql_field("bcd.lastInventoried", "catalog").catalog_inventory_only
    assert get_cql_field("dc.identifier", "catalog").normalization == "identifier"
    assert get_cql_field("bcd.barcode", "usage").normalization == "barcode"
    assert "bcd.lastInventoried" not in {
        field["index"] for field in catalog_cql_schema()["indexes"]
    }
