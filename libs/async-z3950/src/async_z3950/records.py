"""Typed normalized catalogue projections; raw MARC remains available separately."""

from typing import TypedDict


class MARCFieldData(TypedDict):
    """Lossless field projection for authority mapper output."""

    tag: str
    indicators: str
    subfields: list[tuple[str, str]]


class CatalogRecord(TypedDict, total=False):
    """Normalized catalogue data returned by profile mappers."""

    record_type: str
    authority_id: str | None
    label: str
    preferred_forms: list[str]
    rejected_forms: list[str]
    title: str
    subtitle: str
    authors: list[str]
    illustrators: list[str]
    isbn: str
    isbns: list[str]
    issn: str
    publisher: str
    publication_year: int
    collection: str
    series_number: str
    language: str
    country_code: str
    marc_country_code: str
    binding_type: str
    binding_statement: str
    level: str
    medium_type: str
    target_audience: str
    keywords: list[str]
    description: str
    dewey_number: str
    page_count: int
    has_illustrations: bool
    illustration_statement: str
    dimensions: str
    physical_size: str
    fields: list[MARCFieldData]
    catalog_protocol: str
    source_name: str
