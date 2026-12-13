"""Sudoc SRU and Z39.50 catalogue integrations."""

from src.shared.catalog_providers import CatalogProviderDefinition

CATALOG_PROVIDER = CatalogProviderDefinition(
    source="sudoc",
    default_timeout=3,
    default_enabled=True,
    identifier_types=frozenset({"isbn", "issn"}),
    default_identifier_types=frozenset({"issn"}),
    endpoint_protocols=frozenset({"sru", "z3950-unimarc"}),
    profile_id="sudoc",
    label_key="cataloging.source_sudoc",
    coverage_label="FR",
    test_query="1163-7706",
    default_z3950_port=10646,
    control_identifier_field="ppn",
    control_identifier_pattern=r"\d{8}[0-9X]",
    reference_url_template="https://www.sudoc.fr/{identifier}",
)
