"""Request contracts for the catalog search API."""

from pydantic import BaseModel, ConfigDict, Field


class CatalogCqlSearchRequest(BaseModel):
    """CQL notice search request with no legacy filter parameters."""

    model_config = ConfigDict(extra="forbid")

    cql: str | None = Field(default=None, max_length=100_000)
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    include_items: bool = False


class CatalogCqlTranslateRequest(BaseModel):
    """Translate hybrid catalog input into the CQL sent to the search endpoint."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=100_000)
