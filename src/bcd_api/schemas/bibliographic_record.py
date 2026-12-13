"""Pydantic schemas for BibliographicRecord model."""

import json
from typing import Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.bcd_api.schemas.common import TimestampMixin
from src.bcd_api.schemas.cover_picker import CoverSelection
from src.shared.constants import BindingType, TargetAudience
from src.shared.field_constraints import persisted_max_length
from src.shared.validators import clean_call_number


class BibliographicRecordBase(BaseModel):
    """Base schema for BibliographicRecord."""

    isbn: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "isbn"),
        description="Identifier with prefix: isbn:NNNN for books, issn:NNNN-NNNX for periodicals",
    )
    title: str = Field(
        ...,
        min_length=1,
        max_length=persisted_max_length("bibliographic_record", "title"),
        description="Title",
    )
    subtitle: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "subtitle"),
        description="Subtitle",
    )
    authors: Optional[list[str]] = Field(None, description="List of authors")
    illustrators: Optional[list[str]] = Field(None, description="List of illustrators")
    publisher: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "publisher"),
        description="Publisher",
    )
    publication_year: Optional[int] = Field(None, ge=1000, le=2100, description="Publication year")
    collection: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "collection"),
        description="Collection/Series",
    )
    series_number: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "series_number"),
        description="Volume number",
    )
    language: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "language"),
        description="ISO 639 language code",
    )
    country_code: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "country_code"),
        description="Country code",
    )
    binding_type: Optional[BindingType] = Field(None, description="Binding type")
    level: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "level"),
        description="Reading level",
    )
    medium_type: str = Field(
        default="Livre",
        max_length=persisted_max_length("bibliographic_record", "medium_type"),
        description="Medium type (any string: Livre, CD, DVD, Bande dessinée, etc.)",
    )
    target_audience: Optional[TargetAudience] = Field(None, description="Target audience")
    keywords: Optional[list[str]] = Field(None, description="Keywords")
    description: Optional[str] = Field(None, description="Description/summary")
    dewey_number: Optional[str] = Field(
        None, description="Dewey classification number (UNIMARC 676$a / INTERMARC 676$i)"
    )
    page_count: Optional[int] = Field(None, ge=0, description="Number of pages")
    has_illustrations: Optional[bool] = Field(None, description="Has illustrations?")
    dimensions: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "dimensions"),
        description="Dimensions",
    )
    physical_size: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "physical_size"),
        description="Full physical description",
    )
    cover_image: Optional[str] = Field(
        None,
        max_length=persisted_max_length("bibliographic_record", "cover_image"),
        description="Local cover filename ({isbn}.jpg)",
    )
    external_links: Optional[str] = Field(
        None, description="External catalogue links, one absolute URL per line"
    )

    @field_validator("external_links")
    @classmethod
    def validate_external_links(cls, value):
        if value is None:
            return None
        links = list(dict.fromkeys(line.strip() for line in value.splitlines() if line.strip()))
        for link in links:
            parsed = urlsplit(link)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
            ):
                raise ValueError("External links must be absolute credential-free HTTP(S) URLs")
        return "\n".join(links) or None


class BibliographicRecordBatchRequest(BaseModel):
    """Batch hydration of catalog notices selected by another workflow."""

    record_ids: list[int] = Field(..., min_length=1, max_length=500)

    @field_validator("record_ids")
    @classmethod
    def ensure_unique_record_ids(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("record_ids must be unique")
        return values


class BibliographicRecordCreate(BibliographicRecordBase):
    """Schema for creating a new bibliographic record."""

    @field_validator("isbn", mode="before")
    @classmethod
    def normalize_isbn(cls, v):
        """Keep the historic prefixed storage format for manual identifiers.

        Find-a-notice classification is intentionally stricter, but manual
        cataloging and old imports may contain provisional identifiers.  Do
        not reject those values at the schema boundary.
        """
        if v is None or str(v).strip() == "":
            return None
        value = str(v).strip()
        if value.lower().startswith(("isbn:", "issn:")):
            return value
        compact = value.replace("-", "").replace(" ", "")
        if len(compact) == 8 or ("-" in value and value.count("-") >= 2 and len(compact) < 13):
            return f"issn:{value}"
        return f"isbn:{value}"

    @field_validator("dewey_number", mode="before")
    @classmethod
    def clean_dewey(cls, v):
        """Clean dewey number to keep only alphanumeric characters, dots, and spaces."""
        return clean_call_number(v)

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "isbn": "978-2-8006-8734-6",
                "title": "Ils ont arrêté mon père",
                "authors": ["Carmi, Danielle"],
                "publisher": "Flammarion",
                "publication_year": 2004,
                "language": "fr",
                "medium_type": "Livre",
                "target_audience": "child",
            }
        }
    )


class BibliographicRecordUpdate(BaseModel):
    """Schema for updating a bibliographic record."""

    isbn: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "isbn")
    )

    @field_validator("isbn", mode="before")
    @classmethod
    def normalize_isbn(cls, v):
        """Keep the historic prefixed storage format for manual identifiers.

        Find-a-notice classification is intentionally stricter, but manual
        cataloging and old imports may contain provisional identifiers.  Do
        not reject those values at the schema boundary.
        """
        if v is None or str(v).strip() == "":
            return None
        value = str(v).strip()
        if value.lower().startswith(("isbn:", "issn:")):
            return value
        compact = value.replace("-", "").replace(" ", "")
        if len(compact) == 8 or ("-" in value and value.count("-") >= 2 and len(compact) < 13):
            return f"issn:{value}"
        return f"isbn:{value}"

    @field_validator("dewey_number", mode="before")
    @classmethod
    def clean_dewey(cls, v):
        """Clean dewey number to keep only alphanumeric characters, dots, and spaces."""
        return clean_call_number(v)

    title: Optional[str] = Field(
        None, min_length=1, max_length=persisted_max_length("bibliographic_record", "title")
    )
    subtitle: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "subtitle")
    )
    authors: Optional[list[str]] = None
    illustrators: Optional[list[str]] = None
    publisher: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "publisher")
    )
    publication_year: Optional[int] = Field(None, ge=1000, le=2100)
    collection: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "collection")
    )
    series_number: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "series_number")
    )
    language: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "language")
    )
    country_code: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "country_code")
    )
    binding_type: Optional[BindingType] = None
    level: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "level")
    )
    medium_type: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "medium_type")
    )
    target_audience: Optional[TargetAudience] = None
    keywords: Optional[list[str]] = None
    description: Optional[str] = None
    page_count: Optional[int] = Field(None, ge=0)
    has_illustrations: Optional[bool] = None
    dimensions: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "dimensions")
    )
    physical_size: Optional[str] = Field(
        None, max_length=persisted_max_length("bibliographic_record", "physical_size")
    )
    dewey_number: Optional[str] = None
    cover_selection: Optional[CoverSelection] = None


class BibliographicRecordResponse(BibliographicRecordBase, TimestampMixin):
    """Schema for bibliographic record response."""

    id: int
    total_items: int
    isbn_value: Optional[str] = None
    identifier_type: str = "isbn"

    model_config = ConfigDict(from_attributes=True)

    @field_validator("authors", "illustrators", "keywords", mode="before")
    @classmethod
    def deserialize_json_fields(cls, v):
        """Deserialize JSON string fields to lists."""
        if isinstance(v, str):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, TypeError):
                return []
        return v or []


class BibliographicRecordSummary(BaseModel):
    """Summary schema for bibliographic record (for lists)."""

    id: int
    isbn: Optional[str]
    isbn_value: Optional[str] = None
    identifier_type: str = "isbn"
    title: str
    authors: Optional[list[str]]
    publication_year: Optional[int]
    medium_type: str
    total_items: int
    cover_image: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("authors", mode="before")
    @classmethod
    def deserialize_authors(cls, v):
        """Deserialize JSON string to list."""
        if isinstance(v, str):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, TypeError):
                return []
        return v or []


class BibliographicRecordWithAvailability(BibliographicRecordResponse):
    """Bibliographic record with availability information."""

    available_items: int = Field(..., description="Number of available items")
    on_loan_items: int = Field(..., description="Number of items on loan")

    model_config = ConfigDict(from_attributes=True)
