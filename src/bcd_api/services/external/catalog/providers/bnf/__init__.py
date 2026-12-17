"""BnF SRU and Z39.50 catalogue integrations."""

from src.shared.catalog_providers import CatalogProviderDefinition

CATALOG_PROVIDER = CatalogProviderDefinition(
    source="bnf",
    default_timeout=2,
    identifier_types=frozenset({"isbn", "issn"}),
    default_identifier_types=frozenset({"isbn"}),
    endpoint_protocols=frozenset({"sru", "sparql", "z3950-intermarc", "z3950-unimarc"}),
    profile_id="bnf",
    label_key="cataloging.source_bnf",
    coverage_label="FR",
    test_query="9782070612758",
    default_enabled_languages=frozenset({"fr"}),
    default_z3950_port=2211,
    control_identifier_field="ark",
    control_identifier_pattern=r"ark:/12148/cb\d{8}[0-9a-z]",
    reference_url_template="https://catalogue.bnf.fr/{identifier}",
    identifier_medium_types={"isbn": "Livre", "issn": "Périodique"},
    protocol_test_queries={"sparql": "Foufours"},
    cover_setting_fields=(),
    cover_resolver_method="find_cover_by_ark",
    cover_resolver_identifier_field="ark",
)
