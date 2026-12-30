"""Pydantic schemas for SystemSettings model."""

import json
from typing import Dict, List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.bcd_api.services.external.catalog.configuration import (
    CATALOG_PROVIDER_DEFINITIONS,
    CATALOG_PROVIDER_IDS,
)
from src.shared.constants import BarcodeType, IDFormat, Language
from src.shared.field_constraints import persisted_max_length


class ShelfLocationSchema(BaseModel):
    """Schema for a shelf location."""

    label: str
    color: Optional[str] = None


class CallNumberRuleSchema(BaseModel):
    """Schema for a call number rule."""

    medium_type: Optional[str] = None
    shelf_location: Optional[str] = None
    pattern: str


class CatalogEndpointSettings(BaseModel):
    """Connection details for one registered SRU, Z39.50, or SPARQL endpoint."""

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    protocol: Literal["sru", "sparql", "z3950-intermarc", "z3950-unimarc"]
    enabled: bool = True
    url: Optional[str] = Field(default=None, max_length=2000)
    host: Optional[str] = Field(default=None, max_length=255)
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    database: Optional[str] = Field(default=None, max_length=255)
    username: Optional[str] = Field(default=None, max_length=255)
    password: Optional[str] = Field(default=None, max_length=1000)
    timeout: Optional[int] = Field(default=None, ge=1, le=60)
    record_encoding: Literal["utf-8", "iso-8859-1"] = "utf-8"

    @model_validator(mode="after")
    def validate_endpoint(self):
        if self.protocol in {"sru", "sparql"}:
            parsed = urlsplit(self.url or "")
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("An SRU or SPARQL endpoint must have an HTTP or HTTPS URL")
        elif not self.host or not self.database or self.port is None:
            raise ValueError("A Z39.50 endpoint needs a host, port, and database")
        if bool(self.username) != bool(self.password):
            raise ValueError("Endpoint username and password must be provided together")
        return self


class CatalogProviderSettings(BaseModel):
    """Generic enabled and timeout values for a registered provider."""

    enabled: Optional[bool] = None
    timeout: Optional[int] = Field(None, ge=1, le=60)
    identifier_types: Optional[List[str]] = None


def _validate_provider_identifier_types(settings: Dict[str, CatalogProviderSettings]):
    for source, configured in settings.items():
        provider = CATALOG_PROVIDER_DEFINITIONS.get(source)
        if provider is None or configured.identifier_types is None:
            continue
        selected = configured.identifier_types
        if len(selected) != len(set(selected)):
            raise ValueError(f"{source} identifier types must be unique")
        if set(selected) - provider.identifier_types:
            raise ValueError(f"Unsupported identifier type for {source}")
    return settings


_ENDPOINT_PROFILE_PROTOCOLS = {
    source: provider.endpoint_protocols
    for source, provider in CATALOG_PROVIDER_DEFINITIONS.items()
    if provider.endpoint_protocols
}


def _validate_catalog_endpoint_map(value):
    if not isinstance(value, dict):
        raise ValueError("Catalog endpoints must be grouped by provider")
    for source, endpoints in value.items():
        supported = _ENDPOINT_PROFILE_PROTOCOLS.get(source)
        if supported is None:
            raise ValueError(f"No endpoint profile is registered for {source}")
        if not isinstance(endpoints, list) or len(endpoints) > 8:
            raise ValueError(f"{source} must have between one and eight endpoints")
        if not endpoints:
            raise ValueError(f"{source} must have at least one configured endpoint")
        normalized = [
            (
                endpoint
                if isinstance(endpoint, CatalogEndpointSettings)
                else CatalogEndpointSettings.model_validate(endpoint)
            )
            for endpoint in endpoints
        ]
        ids = [endpoint.id for endpoint in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{source} endpoint identifiers must be unique")
        if any(endpoint.protocol not in supported for endpoint in normalized):
            raise ValueError(f"Unsupported {source} endpoint protocol")
    return value


class SystemSettingsResponse(BaseModel):
    """Schema for system settings response."""

    id: int = Field(1, description="Always 1 (singleton)")
    id_format: IDFormat
    id_validation_regex: str = Field(
        ..., max_length=persisted_max_length("system_settings", "id_validation_regex")
    )
    id_length_min: int
    id_length_max: int
    barcode_type: BarcodeType
    borrower_barcode_prefix: str = Field(
        ..., max_length=persisted_max_length("system_settings", "borrower_barcode_prefix")
    )
    item_barcode_prefix: str = Field(
        ..., max_length=persisted_max_length("system_settings", "item_barcode_prefix")
    )
    loan_limit_default: int
    loan_limit_warning: int
    loan_limit_teacher: int
    loan_duration_days: int
    renewal_limit: int
    hold_expiration_days: int
    hold_queue_enabled: bool
    max_holds_per_borrower: int
    language: Language
    date_format: str = Field(..., max_length=persisted_max_length("system_settings", "date_format"))
    academic_year_start_month: int
    academic_year_current: str = Field(
        ..., max_length=persisted_max_length("system_settings", "academic_year_current")
    )
    library_name: str = Field(
        ..., max_length=persisted_max_length("system_settings", "library_name")
    )
    library_code: Optional[str] = Field(
        ..., max_length=persisted_max_length("system_settings", "library_code")
    )
    catalog_medium_types: Optional[str] = None
    catalog_genres: Optional[str] = None
    catalog_languages: Optional[str] = None
    catalog_levels: Optional[str] = None
    catalog_provider_order: List[str] = Field(default_factory=lambda: list(CATALOG_PROVIDER_IDS))
    catalog_provider_settings: Dict[str, CatalogProviderSettings] = Field(default_factory=dict)
    catalog_endpoints: Dict[str, List[CatalogEndpointSettings]] = Field(default_factory=dict)
    cover_custom_url_enabled: bool = True
    cover_custom_url_timeout: int = Field(2, ge=1, le=60)
    cover_image_url_pattern: str = ""
    cover_amazon_enabled: bool = True
    cover_amazon_timeout: int = Field(2, ge=1, le=60)
    cover_openlibrary_enabled: bool = True
    cover_openlibrary_timeout: int = Field(2, ge=1, le=60)
    cover_google_books_enabled: bool = True
    cover_google_books_timeout: int = Field(2, ge=1, le=60)
    cover_geobib_enabled: bool = True
    cover_geobib_timeout: int = Field(2, ge=1, le=60)
    cover_download_delay_seconds: int = Field(60, ge=0, le=300)
    inventory_search_result_limit: int = 200
    dewey_colors_enabled: bool = True
    dewey_colors: Optional[List[str]] = None
    catalog_shelf_locations: Optional[List[ShelfLocationSchema]] = None
    catalog_call_number_rules: Optional[List[CallNumberRuleSchema]] = None

    @field_validator("dewey_colors", mode="before")
    @classmethod
    def parse_dewey_colors(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return []
        return v

    @field_validator("catalog_provider_order", mode="before")
    @classmethod
    def parse_catalog_provider_order(cls, value):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                value = []
        requested = value if isinstance(value, list) else []
        selected = [source for source in requested if source in CATALOG_PROVIDER_IDS]
        selected = list(dict.fromkeys(selected))
        return selected + [source for source in CATALOG_PROVIDER_IDS if source not in selected]

    @field_validator("catalog_endpoints", mode="before")
    @classmethod
    def parse_catalog_endpoints(cls, value):
        from src.bcd_api.services.external.catalog.configuration import (
            default_catalog_endpoints,
            normalize_catalog_endpoint_protocols,
        )

        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                value = None
        if value is None:
            return default_catalog_endpoints()
        value = normalize_catalog_endpoint_protocols(value, default_catalog_endpoints())
        configured = _validate_catalog_endpoint_map(value)
        defaults = default_catalog_endpoints()
        return {**defaults, **configured}

    @field_validator("catalog_endpoints")
    @classmethod
    def validate_catalog_endpoints(cls, value):
        return _validate_catalog_endpoint_map(value)

    @field_validator("catalog_provider_order")
    @classmethod
    def require_unique_catalog_provider_order(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Catalog providers must appear only once in the order")
        if set(value) != set(CATALOG_PROVIDER_IDS):
            raise ValueError("Catalog provider order must contain every supported provider")
        return value

    @field_validator("catalog_provider_settings", mode="before")
    @classmethod
    def parse_catalog_provider_settings(cls, value):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                value = {}
        return value if isinstance(value, dict) else {}

    @model_validator(mode="after")
    def populate_catalog_provider_settings(self):
        settings = {}
        for source, provider in CATALOG_PROVIDER_DEFINITIONS.items():
            configured = self.catalog_provider_settings.get(source)
            settings[source] = CatalogProviderSettings(
                enabled=(
                    configured.enabled
                    if configured and configured.enabled is not None
                    else provider.enabled_by_default_for_language(self.language)
                ),
                timeout=(
                    configured.timeout
                    if configured and configured.timeout is not None
                    else provider.default_timeout
                ),
                identifier_types=(
                    configured.identifier_types
                    if configured and configured.identifier_types is not None
                    else sorted(provider.identifier_types)
                ),
            )
        self.catalog_provider_settings = settings
        return self

    @field_validator("cover_image_url_pattern", mode="before")
    @classmethod
    def use_legacy_cover_url_pattern(cls, value):
        if value is None:
            from src.bcd_api.core.config import settings

            return settings.cover_image_url_pattern
        return value

    @field_validator("catalog_shelf_locations", mode="before")
    @classmethod
    def parse_shelf_locations(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return []
        return v

    @field_validator("catalog_call_number_rules", mode="before")
    @classmethod
    def parse_call_number_rules(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return []
        return v

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "id_format": "numeric",
                "id_validation_regex": "^\\d+$",
                "id_length_min": 1,
                "id_length_max": 10,
                "barcode_type": "code39",
                "borrower_barcode_prefix": "%",
                "item_barcode_prefix": ".",
                "loan_limit_default": 2,
                "loan_limit_warning": 1,
                "loan_limit_teacher": 5,
                "loan_duration_days": 14,
                "renewal_limit": 2,
                "hold_expiration_days": 3,
                "hold_queue_enabled": True,
                "language": "fr",
                "date_format": "DD/MM/YYYY",
                "academic_year_start_month": 9,
                "academic_year_current": "2025-2026",
                "library_name": "BCD École Primaire",
                "library_code": "EPH-BCD-001",
            }
        },
    )


class SystemSettingsUpdate(BaseModel):
    """Schema for updating system settings."""

    id_format: Optional[IDFormat] = None
    id_validation_regex: Optional[str] = Field(
        None, max_length=persisted_max_length("system_settings", "id_validation_regex")
    )
    id_length_min: Optional[int] = Field(None, ge=1)
    id_length_max: Optional[int] = Field(None, ge=1, le=50)
    barcode_type: Optional[BarcodeType] = None
    borrower_barcode_prefix: Optional[str] = Field(
        None, max_length=persisted_max_length("system_settings", "borrower_barcode_prefix")
    )
    item_barcode_prefix: Optional[str] = Field(
        None, max_length=persisted_max_length("system_settings", "item_barcode_prefix")
    )
    loan_limit_default: Optional[int] = Field(None, ge=1, le=10)
    loan_limit_warning: Optional[int] = Field(None, ge=0, le=10)
    loan_limit_teacher: Optional[int] = Field(None, ge=1, le=20)
    loan_duration_days: Optional[int] = Field(None, ge=1, le=365)
    renewal_limit: Optional[int] = Field(None, ge=0, le=10)
    hold_expiration_days: Optional[int] = Field(None, ge=1, le=30)
    hold_queue_enabled: Optional[bool] = None
    max_holds_per_borrower: Optional[int] = Field(None, ge=1, le=10)
    language: Optional[Language] = None
    date_format: Optional[str] = Field(
        None, max_length=persisted_max_length("system_settings", "date_format")
    )
    academic_year_start_month: Optional[int] = Field(None, ge=1, le=12)
    academic_year_current: Optional[str] = Field(
        None,
        max_length=persisted_max_length("system_settings", "academic_year_current"),
        pattern=r"^\d{4}-\d{4}$",
    )
    library_name: Optional[str] = Field(
        None, max_length=persisted_max_length("system_settings", "library_name")
    )
    library_code: Optional[str] = Field(
        None, max_length=persisted_max_length("system_settings", "library_code")
    )
    catalog_medium_types: Optional[str] = None
    catalog_genres: Optional[str] = None
    catalog_languages: Optional[str] = None
    catalog_levels: Optional[str] = None
    catalog_provider_order: Optional[List[str]] = None
    catalog_provider_settings: Optional[Dict[str, CatalogProviderSettings]] = None
    catalog_endpoints: Optional[Dict[str, List[CatalogEndpointSettings]]] = None
    cover_custom_url_enabled: Optional[bool] = None
    cover_custom_url_timeout: Optional[int] = Field(None, ge=1, le=60)
    cover_image_url_pattern: Optional[str] = Field(None, max_length=2000)
    cover_amazon_enabled: Optional[bool] = None
    cover_amazon_timeout: Optional[int] = Field(None, ge=1, le=60)
    cover_openlibrary_enabled: Optional[bool] = None
    cover_openlibrary_timeout: Optional[int] = Field(None, ge=1, le=60)
    cover_google_books_enabled: Optional[bool] = None
    cover_google_books_timeout: Optional[int] = Field(None, ge=1, le=60)
    cover_geobib_enabled: Optional[bool] = None
    cover_geobib_timeout: Optional[int] = Field(None, ge=1, le=60)
    cover_download_delay_seconds: Optional[int] = Field(None, ge=0, le=300)
    inventory_search_result_limit: Optional[int] = Field(None, ge=1, le=1000)
    dewey_colors_enabled: Optional[bool] = None
    dewey_colors: Optional[List[str]] = None
    catalog_shelf_locations: Optional[List[ShelfLocationSchema]] = None
    catalog_call_number_rules: Optional[List[CallNumberRuleSchema]] = None

    @field_validator("catalog_provider_order")
    @classmethod
    def validate_catalog_provider_order_update(cls, value):
        if value is not None and (
            len(value) != len(CATALOG_PROVIDER_IDS)
            or len(set(value)) != len(value)
            or set(value) != set(CATALOG_PROVIDER_IDS)
        ):
            raise ValueError("Catalog provider order must list each supported provider once")
        return value

    @field_validator("catalog_provider_settings")
    @classmethod
    def validate_catalog_provider_settings_update(cls, value):
        if value is not None and set(value) - set(CATALOG_PROVIDER_IDS):
            raise ValueError("Settings contain an unknown catalog provider")
        return _validate_provider_identifier_types(value) if value is not None else value

    @field_validator("catalog_endpoints")
    @classmethod
    def validate_catalog_endpoints_update(cls, value):
        if value is not None:
            return _validate_catalog_endpoint_map(value)
        return value
