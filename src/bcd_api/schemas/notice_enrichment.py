"""Pydantic schemas for bibliographic notice enrichment."""

from typing import Annotated, Any, Dict, Literal, Optional
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from src.bcd_api.services.external.catalog.configuration import CATALOG_PROVIDER_DEFINITIONS
from src.shared.constants import NOTICE_ENRICHMENT_LOT_SIZE

NoticeEnrichmentApplyMode = Literal["fill_missing", "overwrite"]
CatalogProtocol = Annotated[
    str,
    StringConstraints(
        min_length=3,
        max_length=64,
        pattern=r"^(sru|jsonld|sparql|z3950-[a-z0-9-]+)$",
    ),
]


NoticeEnrichmentField = Literal[
    "subtitle",
    "authors",
    "illustrators",
    "publisher",
    "publication_year",
    "collection",
    "series_number",
    "language",
    "country_code",
    "binding_type",
    "page_count",
    "has_illustrations",
    "dimensions",
    "physical_size",
    "keywords",
    "description",
    "cover_image",
    "external_links",
]


class NoticeEnrichmentPreviewRequest(BaseModel):
    """Prepare one bounded, read-only preview lot for selected notices."""

    record_ids: list[int] = Field(..., min_length=1, max_length=NOTICE_ENRICHMENT_LOT_SIZE)
    fields: list[NoticeEnrichmentField] = Field(..., min_length=1)
    preferred_fields: list[NoticeEnrichmentField] = Field(default_factory=list)
    providers: Optional[list[str]] = Field(default=None, min_length=1)
    use_identifiers: bool = True
    use_title_author: bool = True
    minimum_match_score: float = Field(0.75, ge=0.5, le=1.0)

    @model_validator(mode="after")
    def require_search_method(self):
        if not self.use_identifiers and not self.use_title_author:
            raise ValueError("at least one search method must be enabled")
        return self

    @field_validator("record_ids")
    @classmethod
    def deduplicate_record_ids(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("record_ids must be unique")
        return values

    @field_validator("fields")
    @classmethod
    def deduplicate_fields(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("fields must be unique")
        return values

    @field_validator("preferred_fields")
    @classmethod
    def validate_preferred_fields(cls, values, info: ValidationInfo):
        if len(values) != len(set(values)):
            raise ValueError("preferred_fields must be unique")
        preview_fields = set(info.data.get("fields", []))
        if not set(values) <= preview_fields:
            raise ValueError("preferred_fields must be included in fields")
        return values

    @field_validator("providers")
    @classmethod
    def validate_providers(cls, values):
        if values is not None and len(values) != len(set(values)):
            raise ValueError("providers must be unique")
        if values is not None and set(values) - set(CATALOG_PROVIDER_DEFINITIONS):
            raise ValueError("providers contains an unknown catalog provider")
        return values


class NoticeEnrichmentFieldPreview(BaseModel):
    current: Any
    proposed: Any
    source: str
    identifier_type: Literal["isbn", "issn", "title_author"]
    match_score: float = Field(..., ge=0, le=1)


class NoticeEnrichmentCandidate(BaseModel):
    candidate_id: str
    title: str
    title_language: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    publication_year: Optional[int] = None
    external_identifier: Optional[str] = None
    reference_url: Optional[str] = None
    cover_url: Optional[HttpUrl] = None
    source: str
    catalog_protocol: Optional[CatalogProtocol] = None
    fields: Dict[str, NoticeEnrichmentFieldPreview] = Field(default_factory=dict)
    field_count: int = Field(..., ge=0)


class NoticeEnrichmentRecordPreview(BaseModel):
    record_id: int
    title: str
    identifier: Optional[str] = None
    current_cover_image: Optional[str] = None
    status: Literal[
        "found",
        "no_candidates",
        "low_confidence",
        "no_author",
        "missing_record",
        "invalid_identifier",
        "disabled",
        "error",
    ]
    candidates: list[NoticeEnrichmentCandidate] = Field(default_factory=list)
    selected_candidate_id: Optional[str] = None
    error: Optional[str] = None


class NoticeEnrichmentPreviewResponse(BaseModel):
    requested_records: int
    records: list[NoticeEnrichmentRecordPreview]


class NoticeEnrichmentCoverSelection(BaseModel):
    """Approved provider cover URL plus an optional edition ISBN for revalidation."""

    source: str
    identifier_type: Literal["isbn", "title_author"]
    identifier: Optional[str] = Field(None, max_length=22)
    cover_url: str = Field(..., min_length=8, max_length=2048)

    @field_validator("source")
    @classmethod
    def validate_cover_provider(cls, source):
        provider = CATALOG_PROVIDER_DEFINITIONS.get(source)
        if provider is None or not (
            provider.cover_resolver_method or provider.cover_setting_fields
        ):
            raise ValueError("Provider does not support cover enrichment")
        return source

    @field_validator("cover_url")
    @classmethod
    def validate_cover_url(cls, value):
        value = value.strip()
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("Cover URL must be an absolute credential-free HTTP(S) URL")
        return value


class NoticeEnrichmentApprovedValue(BaseModel):
    """One user-approved update; provenance metadata is descriptive, not authorization."""

    value: Any
    # Older clients omit this snapshot; they may fill an empty field but cannot overwrite.
    expected_current: Any = None
    source: str = Field(
        ..., description="Client-provided audit label; not evidence of authorization."
    )
    identifier_type: Literal["isbn", "issn", "title_author"]
    match_score: float = Field(..., ge=0, le=1)
    apply_mode: NoticeEnrichmentApplyMode
    manual_edit: bool = False
    cover_selection: Optional[NoticeEnrichmentCoverSelection] = None

    @field_validator("source")
    @classmethod
    def validate_provider_source(cls, source):
        if source not in CATALOG_PROVIDER_DEFINITIONS:
            raise ValueError("Unknown catalog provider")
        return source


class NoticeEnrichmentApprovedRecord(BaseModel):
    """Authenticated client approval; candidate_id is a descriptive correlation label."""

    record_id: int = Field(..., ge=1)
    candidate_id: str = Field(
        ..., description="Client-provided correlation label, not verified server-side."
    )
    values: Dict[str, NoticeEnrichmentApprovedValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_approved_values(self):
        if not self.values:
            raise ValueError("an enrichment must contain approved field values")
        return self

    @field_validator("values")
    @classmethod
    def validate_values(cls, values):
        allowed = set(NoticeEnrichmentField.__args__)
        if not values.keys() <= allowed:
            raise ValueError("values contains unsupported notice fields")
        if any(item.value is None for item in values.values()):
            raise ValueError("approved enrichment values cannot be null")
        for field, item in values.items():
            if field == "cover_image":
                if item.cover_selection is None:
                    raise ValueError("cover_image requires a validated cover selection")
                if "expected_current" not in item.model_fields_set:
                    raise ValueError("cover_image requires a current-value snapshot")
                if not isinstance(item.value, str) or item.value != item.cover_selection.cover_url:
                    raise ValueError("cover_image value must match the selected cover URL")
                if item.source != item.cover_selection.source:
                    raise ValueError("cover selection source must match field provenance")
                if item.identifier_type != item.cover_selection.identifier_type:
                    raise ValueError("cover selection lookup mode must match field provenance")
                provider = CATALOG_PROVIDER_DEFINITIONS.get(item.source)
                if provider is None or not (
                    provider.cover_resolver_method or provider.cover_setting_fields
                ):
                    raise ValueError("cover_image is not supported by this provider")
            elif item.cover_selection is not None:
                raise ValueError("cover selection is only valid for cover_image")
        provenance = {
            (item.source, item.identifier_type, item.match_score) for item in values.values()
        }
        if len(provenance) > 1:
            raise ValueError("all approved field values must come from one candidate document")
        return values


class NoticeEnrichmentApplyRequest(BaseModel):
    """Apply one approved preview lot without overwriting fields changed meanwhile."""

    fields: list[NoticeEnrichmentField] = Field(..., min_length=1)
    records: list[NoticeEnrichmentApprovedRecord] = Field(
        ..., min_length=1, max_length=NOTICE_ENRICHMENT_LOT_SIZE
    )

    @field_validator("records")
    @classmethod
    def ensure_unique_records(cls, values, info: ValidationInfo):
        ids = [record.record_id for record in values]
        if len(ids) != len(set(ids)):
            raise ValueError("records must be unique")
        selected_fields = info.data.get("fields")
        if selected_fields is not None:
            selected_fields = set(selected_fields)
            if any(not set(record.values) <= selected_fields for record in values):
                raise ValueError("record values must be included in the selected fields")
        return values


class NoticeEnrichmentAppliedRecord(BaseModel):
    record_id: int
    values: Dict[str, Any]


class NoticeEnrichmentRejectedField(BaseModel):
    record_id: int
    field: NoticeEnrichmentField
    reason: str


class NoticeEnrichmentApplyResponse(BaseModel):
    records_updated: int
    fields_updated: int
    records_not_found: int = 0
    fields_skipped_changed: int = 0
    fields_skipped_existing: int = 0
    rejected: list[NoticeEnrichmentRejectedField] = Field(default_factory=list)
    applied: list[NoticeEnrichmentAppliedRecord] = Field(default_factory=list)
    records_skipped_changed: int = Field(0, deprecated=True)
