"""Request schemas for the Find a notice cataloging workflow."""

from typing import Optional

from pydantic import BaseModel, Field, field_validator

from src.bcd_api.services.external.catalog.configuration import CATALOG_PROVIDER_IDS

ExternalSource = str


class NoticeLookupRequest(BaseModel):
    """Request to call exactly one external catalog source."""

    query: str = Field(..., min_length=1, max_length=200)
    source: ExternalSource = Field(..., min_length=1, max_length=64)
    include_external_on_local_match: bool = False

    @field_validator("source")
    @classmethod
    def validate_registered_source(cls, value):
        if value not in CATALOG_PROVIDER_IDS:
            raise ValueError("Unknown external catalog source")
        return value


class ExternalSourceTestRequest(BaseModel):
    """Optional identifier used by the Settings source test button."""

    query: Optional[str] = Field(None, max_length=200)
