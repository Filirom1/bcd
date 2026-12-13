"""Composable endpoint, record, query and catalogue configuration types."""

import codecs
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Optional

from .ber import encode_oid
from .records import CatalogRecord

Bib1Attributes = tuple[tuple[int, int], ...]
RecordParser = Callable[..., Optional[CatalogRecord]]
ResultRanker = Callable[[list[CatalogRecord], str, Optional[str]], list[CatalogRecord]]


@dataclass(frozen=True)
class Z3950TargetConfig:
    """Connection parameters for one concrete Z39.50 endpoint/database."""

    host: str
    port: int
    database: str
    authentication: Optional[str] = None
    timeout: float = 20.0
    rate_limit: float = 0.0

    def __post_init__(self) -> None:
        if not self.host or not 1 <= self.port <= 65535 or not self.database:
            raise ValueError("Invalid Z39.50 target endpoint")
        if self.authentication is not None and (
            not self.authentication
            or any(not " " <= character <= "~" for character in self.authentication)
        ):
            raise ValueError("Open authentication must be a non-empty VisibleString")
        if self.timeout <= 0 or self.rate_limit < 0:
            raise ValueError("Invalid Z39.50 target timeout or rate limit")


@dataclass(frozen=True)
class Z3950RecordProfile:
    """Record syntax, element set, charset and record decoders."""

    syntax_oid: str
    parser: Optional[RecordParser] = None
    encoding: str = "utf-8"
    element_set: str = "F"
    authority_parser: Optional[RecordParser] = None
    parser_options: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.syntax_oid or not self.element_set:
            raise ValueError("Record profile must define syntax OID and element set")
        encode_oid(self.syntax_oid)
        if self.encoding != "auto":
            codecs.lookup(self.encoding)
        if self.parser is not None and not callable(self.parser):
            raise ValueError("Record parser must be callable")
        if self.authority_parser is not None and not callable(self.authority_parser):
            raise ValueError("Authority parser must be callable")
        options = dict(self.parser_options)
        if any(not isinstance(key, str) or not key for key in options):
            raise ValueError("Record parser option names must be non-empty strings")
        object.__setattr__(self, "parser_options", MappingProxyType(options))


@dataclass(frozen=True)
class Z3950QueryProfile:
    """Optional semantic indexes and term-building conveniences."""

    index_attributes: Mapping[str, Bib1Attributes]
    title_search_mode: Literal["single", "and_words"] = "single"
    author_search_mode: Literal["single", "first_word", "and_words"] = "single"
    max_title_terms: int = 4
    query_normalizer: Optional[Callable[[str], str]] = None

    def __post_init__(self) -> None:
        if self.title_search_mode not in {"single", "and_words"}:
            raise ValueError("Unsupported title search mode")
        if self.author_search_mode not in {"single", "first_word", "and_words"}:
            raise ValueError("Unsupported author search mode")
        if self.max_title_terms < 1:
            raise ValueError("max_title_terms must be positive")
        if self.query_normalizer is not None and not callable(self.query_normalizer):
            raise ValueError("Query normalizer must be callable")
        indexes = {name: tuple(attributes) for name, attributes in self.index_attributes.items()}
        if any(not name or not attributes for name, attributes in indexes.items()):
            raise ValueError("Index names and attributes must not be empty")
        if any(
            len(attribute) != 2
            or not all(isinstance(value, int) and value >= 0 for value in attribute)
            for attributes in indexes.values()
            for attribute in attributes
        ):
            raise ValueError("Search attributes must be non-negative integer pairs")
        object.__setattr__(self, "index_attributes", MappingProxyType(indexes))


@dataclass(frozen=True)
class Z3950CatalogPolicy:
    """Optional catalogue operations and application-level result handling."""

    source_name: Optional[str] = None
    log_label: str = ""
    isbn_query_batch_limit: int = 0
    isbn_bulk_batch_size: int = 100
    result_ranker: Optional[ResultRanker] = None

    def __post_init__(self) -> None:
        if self.source_name is not None and not self.source_name:
            raise ValueError("Source name must not be empty")
        if self.isbn_query_batch_limit < 0 or self.isbn_bulk_batch_size < 1:
            raise ValueError("ISBN batch limits must be non-negative/positive")
        if 0 < self.isbn_query_batch_limit < 2:
            raise ValueError("Batched ISBN queries need room for equivalent ISBN-10/13 forms")
        if self.result_ranker is not None and not callable(self.result_ranker):
            raise ValueError("Result ranker must be callable")


@dataclass(frozen=True)
class Z3950Profile:
    """Named composition of a record format, optional query profile and policy."""

    name: str
    protocol_label: str
    record: Z3950RecordProfile
    attribute_set_oid: str = "1.2.840.10003.3.1"
    query_encoding: str = "utf-8"
    query: Optional[Z3950QueryProfile] = None
    catalog: Z3950CatalogPolicy = field(default_factory=Z3950CatalogPolicy)

    def __post_init__(self) -> None:
        if not self.name or not self.protocol_label:
            raise ValueError("Z39.50 profile name and protocol label must not be empty")
        encode_oid(self.attribute_set_oid)
        codecs.lookup(self.query_encoding)
        if self.query is None and self.catalog.isbn_query_batch_limit:
            raise ValueError("Batched ISBN searches require a query profile")
        if (
            self.query is not None
            and self.catalog.isbn_query_batch_limit
            and "isbn" not in self.query.index_attributes
        ):
            raise ValueError("Batched ISBN searches require an ISBN index")

    @property
    def log_label(self) -> str:
        return self.catalog.log_label or self.name
