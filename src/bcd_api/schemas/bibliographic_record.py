"""Pydantic schemas for BibliographicRecord model."""

import json
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.bcd_api.schemas.common import TimestampMixin
from src.bcd_api.schemas.cover_picker import CoverSelection
from src.shared.constants import BindingType, TargetAudience
from src.shared.validators import clean_call_number


class BibliographicRecordBase(BaseModel):
    """Base schema for BibliographicRecord."""

    isbn: Optional[str] = Field(
        None,
        max_length=22,
        description="Identifier with prefix: isbn:NNNN for books, issn:NNNN-NNNX for periodicals",
    )
    title: str = Field(..., min_length=1, max_length=500, description="Title")
    subtitle: Optional[str] = Field(None, max_length=500, description="Subtitle")
    authors: Optional[list[str]] = Field(None, description="List of authors")
    illustrators: Optional[list[str]] = Field(None, description="List of illustrators")
    publisher: Optional[str] = Field(None, max_length=200, description="Publisher")
    publication_year: Optional[int] = Field(None, ge=1000, le=2100, description="Publication year")
    collection: Optional[str] = Field(None, max_length=200, description="Collection/Series")
    series_number: Optional[str] = Field(None, max_length=50, description="Volume number")
    language: Optional[str] = Field(None, max_length=10, description="ISO 639 language code")
    country_code: Optional[str] = Field(None, max_length=5, description="Country code")
    binding_type: Optional[BindingType] = Field(None, description="Binding type")
    level: Optional[str] = Field(None, max_length=50, description="Reading level")
    medium_type: str = Field(
        default="Livre",
        max_length=50,
        description="Medium type (any string: Livre, CD, DVD, Bande dessinée, etc.)",
    )
    target_audience: Optional[TargetAudience] = Field(None, description="Target audience")
    keywords: Optional[list[str]] = Field(None, description="Keywords")
    description: Optional[str] = Field(None, description="Description/summary")
    dewey_number: Optional[str] = Field(
        None, description="Dewey classification number from BnF 676$a"
    )
    page_count: Optional[int] = Field(None, ge=0, description="Number of pages")
    has_illustrations: Optional[bool] = Field(None, description="Has illustrations?")
    dimensions: Optional[str] = Field(None, max_length=50, description="Dimensions")
    physical_size: Optional[str] = Field(
        None, max_length=100, description="Full physical description"
    )
    cover_image: Optional[str] = Field(
        None, max_length=50, description="Local cover filename ({isbn}.jpg)"
    )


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

    isbn: Optional[str] = Field(None, max_length=22)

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

    title: Optional[str] = Field(None, min_length=1, max_length=500)
    subtitle: Optional[str] = Field(None, max_length=500)
    authors: Optional[list[str]] = None
    illustrators: Optional[list[str]] = None
    publisher: Optional[str] = Field(None, max_length=200)
    publication_year: Optional[int] = Field(None, ge=1000, le=2100)
    collection: Optional[str] = Field(None, max_length=200)
    series_number: Optional[str] = Field(None, max_length=50)
    language: Optional[str] = Field(None, max_length=10)
    country_code: Optional[str] = Field(None, max_length=5)
    binding_type: Optional[BindingType] = None
    level: Optional[str] = Field(None, max_length=50)
    medium_type: Optional[str] = Field(None, max_length=50)
    target_audience: Optional[TargetAudience] = None
    keywords: Optional[list[str]] = None
    description: Optional[str] = None
    page_count: Optional[int] = Field(None, ge=0)
    has_illustrations: Optional[bool] = None
    dimensions: Optional[str] = Field(None, max_length=50)
    physical_size: Optional[str] = Field(None, max_length=100)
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
