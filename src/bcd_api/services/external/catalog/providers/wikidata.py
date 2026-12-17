"""Wikidata SPARQL catalogue source registration."""

from src.shared.catalog_providers import CatalogProviderDefinition

CATALOG_PROVIDER = CatalogProviderDefinition(
    source="wikidata",
    default_timeout=5,
    identifier_types=frozenset({"isbn", "issn"}),
    default_identifier_types=frozenset({"isbn", "issn"}),
    endpoint_protocols=frozenset({"sparql"}),
    profile_id="wikidata",
    label_key="cataloging.source_wikidata",
    coverage_label="International",
    test_query="9780141439518",
    default_enabled_languages=frozenset(),
    protocol_test_queries={"sparql": "Harry Potter and the Philosopher's Stone"},
    identifier_medium_types={"isbn": "Livre", "issn": "Périodique"},
)
