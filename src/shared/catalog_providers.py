"""Declarative metadata for the catalog providers supported by BCD."""

import re
from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class CatalogProviderDefinition:
    """Capabilities and settings keys for one catalog source."""

    source: str
    default_timeout: int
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
    identifier_medium_types: Mapping[str, str] = field(default_factory=dict)
    protocol_test_queries: Mapping[str, str] = field(default_factory=dict)
    cover_setting_fields: tuple[str, ...] = ()
    cover_resolver_method: str | None = None
    cover_resolver_identifier_field: str | None = None
    # None enables the provider for every language; an empty set disables it.
    default_enabled_languages: frozenset[str] | None = None

    def enabled_by_default_for_language(self, language: str | None = None) -> bool:
        """Return the default enabled state for the selected UI language."""
        if self.default_enabled_languages is None:
            return True
        language_value = getattr(language, "value", language) or ""
        language_code = str(language_value).lower().split("-", 1)[0]
        return language_code in self.default_enabled_languages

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
