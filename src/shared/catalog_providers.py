"""Declarative metadata for the catalog providers supported by BCD."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CatalogProviderDefinition:
    """Capabilities and settings keys for one catalog source."""

    source: str
    default_timeout: int
    default_enabled: bool
    identifier_types: frozenset[str]
    profile_id: str
    label_key: str
    coverage_label: str
    test_query: str
    supports_text_search: bool = True
    default_identifier_types: frozenset[str] | None = None
    endpoint_protocols: frozenset[str] = frozenset()
    default_z3950_port: int | None = None
    control_identifier_field: str | None = None
    control_identifier_pattern: str | None = None
    reference_url_template: str | None = None
    cover_setting_fields: tuple[str, ...] = ()
    cover_resolver_method: str | None = None
    cover_resolver_identifier_field: str | None = None

    def reference_url(self, record: dict) -> str | None:
        """Build the public record URL declared for this provider, if any."""
        if not (
            self.control_identifier_field
            and self.control_identifier_pattern
            and self.reference_url_template
        ):
            return None
        identifier = str(record.get(self.control_identifier_field) or "").strip()
        if not re.fullmatch(self.control_identifier_pattern, identifier, re.IGNORECASE):
            return None
        return self.reference_url_template.format(identifier=identifier)
