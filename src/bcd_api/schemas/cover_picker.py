"""Contracts for progressive provider cover lookup and explicit cover selection."""

from enum import StrEnum
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class CoverSource(StrEnum):
    CUSTOM_URL = "custom_url"
    AMAZON = "amazon"
    OPENLIBRARY = "openlibrary"
    GOOGLE_BOOKS = "google_books"
    GEOBIB = "geobib"
    BNF = "bnf"


class CoverProviderPreview(BaseModel):
    source: CoverSource
    status: Literal["candidate", "not_found", "disabled", "error", "rate_limited"]
    cover_url: Optional[str] = None
    fallback_urls: list[str] = Field(default_factory=list)
    error: Optional[str] = None

    @field_validator("cover_url", mode="before")
    @classmethod
    def validate_cover_url(cls, value):
        if value is None:
            return None
        return _validate_public_image_url(value)

    @field_validator("fallback_urls", mode="before")
    @classmethod
    def validate_fallback_urls(cls, values):
        return [_validate_public_image_url(value) for value in (values or [])]


class CoverPickerPreviewResponse(BaseModel):
    identifier: str
    providers: list[CoverProviderPreview]


class CoverSelection(BaseModel):
    """A librarian-selected URL, revalidated against its provider before fetch."""

    source: CoverSource
    identifier: str = Field(min_length=8, max_length=22)
    cover_url: str = Field(min_length=8, max_length=2048)

    @field_validator("identifier")
    @classmethod
    def validate_identifier(cls, value):
        value = value.strip()
        if value.lower().startswith("issn:"):
            raise ValueError("Cover selection requires an ISBN")
        return value

    @field_validator("cover_url")
    @classmethod
    def validate_cover_url(cls, value):
        return _validate_public_image_url(value)


def _validate_public_image_url(value: str) -> str:
    value = str(value).strip()
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Cover URL must be an absolute credential-free HTTP(S) URL")
    return value
