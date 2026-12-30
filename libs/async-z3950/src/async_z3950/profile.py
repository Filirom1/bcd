"""Composable endpoint, record, query and catalogue configuration types."""

import codecs
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Optional

from .ber import encode_oid

Bib1Attributes = tuple[tuple[int, int], ...]
RecordParser = Callable[..., Optional[dict[str, object]]]
ResultRanker = Callable[[list[dict[str, object]], str, Optional[str]], list[dict[str, object]]]


@dataclass(frozen=True)
class Z3950TargetConfig:
    """Connection parameters for one concrete Z39.50 endpoint/database."""

    host: str
    port: int
    database: str
    authentication: Optional[str] = None
    timeout: float = 20.0
    rate_limit: float = 0.0
    user_id: Optional[str] = None
    group_id: Optional[str] = None
    password: Optional[str] = None
    max_message_size: int = 16 * 1024 * 1024
    preferred_message_size: Optional[int] = None
    maximum_record_size: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.host or not 1 <= self.port <= 65535 or not self.database:
            raise ValueError("Invalid Z39.50 target endpoint")
        if self.authentication is not None and (
            not self.authentication
            or any(not " " <= character <= "~" for character in self.authentication)
        ):
            raise ValueError("Open authentication must be a non-empty VisibleString")
        idpass_values = (self.user_id, self.group_id, self.password)
        if self.authentication is not None and any(value is not None for value in idpass_values):
            raise ValueError("Open authentication and idPass authentication are mutually exclusive")
        if any(
            value is not None and (not isinstance(value, str) or not value)
            for value in idpass_values
        ):
            raise ValueError("idPass credentials, when provided, must be non-empty strings")
        if self.timeout <= 0 or self.rate_limit < 0:
            raise ValueError("Invalid Z39.50 target timeout or rate limit")
        if isinstance(self.max_message_size, bool) or not isinstance(self.max_message_size, int):
            raise ValueError("max_message_size must be a positive integer")
        preferred_size = (
            self.max_message_size
            if self.preferred_message_size is None
            else self.preferred_message_size
        )
        maximum_size = (
            self.max_message_size if self.maximum_record_size is None else self.maximum_record_size
        )
        if (
            not 1 <= self.max_message_size <= 2**31 - 1
            or isinstance(preferred_size, bool)
            or not isinstance(preferred_size, int)
            or not 1 <= preferred_size <= self.max_message_size
            or isinstance(maximum_size, bool)
            or not isinstance(maximum_size, int)
            or not 1 <= maximum_size <= self.max_message_size
        ):
            raise ValueError("Invalid Z39.50 message size limits")
        object.__setattr__(self, "preferred_message_size", preferred_size)
        object.__setattr__(self, "maximum_record_size", maximum_size)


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
    """Optional generic batching, logging and caller-supplied ranking settings."""

    log_label: str = ""
    isbn_query_batch_limit: int = 0
    isbn_bulk_batch_size: int = 100
    result_ranker: Optional[ResultRanker] = None

    def __post_init__(self) -> None:
        if self.isbn_query_batch_limit < 0 or self.isbn_bulk_batch_size < 1:
            raise ValueError("ISBN batch limits must be non-negative/positive")
        if 0 < self.isbn_query_batch_limit < 2:
            raise ValueError("Batched ISBN queries need room for equivalent ISBN-10/13 forms")
        if self.result_ranker is not None and not callable(self.result_ranker):
            raise ValueError("Result ranker must be callable")


@dataclass(frozen=True)
class Z3950Profile:
    """Named composition of a record format, query profile and optional policy."""

    name: str
    record: Z3950RecordProfile
    attribute_set_oid: str = "1.2.840.10003.3.1"
    query_encoding: str = "utf-8"
    query: Optional[Z3950QueryProfile] = None
    catalog: Z3950CatalogPolicy = field(default_factory=Z3950CatalogPolicy)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Z39.50 profile name must not be empty")
        encode_oid(self.attribute_set_oid)
        codecs.lookup(self.query_encoding)
        if self.catalog.isbn_query_batch_limit and self.query is None:
            raise ValueError("Batched ISBN searches require a query profile")
        if (
            self.catalog.isbn_query_batch_limit
            and self.query is not None
            and "isbn" not in self.query.index_attributes
        ):
            raise ValueError("Batched ISBN searches require an ISBN index")

    @property
    def log_label(self) -> str:
        return self.catalog.log_label or self.name
