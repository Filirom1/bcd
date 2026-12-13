"""Composable SRU endpoint and record/query profiles."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Optional

SRURecordParser = Callable[..., Any]
_CQL_RELATIONS = frozenset(
    {
        "=",
        "==",
        "<>",
        "<",
        "<=",
        ">",
        ">=",
        "all",
        "any",
        "encloses",
        "exact",
        "overlaps",
        "scr",
        "within",
    }
)
_CQL_MODIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]*(?:=[A-Za-z0-9_.:-]+)?$")


@dataclass(frozen=True)
class SRUTargetConfig:
    """HTTP endpoint and request policy for one SRU service."""

    endpoint: str
    version: str = "1.2"
    timeout: float = 20.0
    rate_limit: float = 0.0
    headers: Mapping[str, str] = field(default_factory=dict)
    auth: tuple[str, str] | None = None
    method: Literal["GET", "POST"] = "GET"

    def __post_init__(self) -> None:
        if not self.endpoint.strip() or not self.version.strip():
            raise ValueError("SRU endpoint and version must not be empty")
        if self.timeout <= 0 or self.rate_limit < 0:
            raise ValueError("Invalid SRU target timeout or rate limit")
        if not isinstance(self.method, str):
            raise ValueError("SRU HTTP method must be GET or POST")
        method = self.method.upper()
        if method not in {"GET", "POST"}:
            raise ValueError("SRU HTTP method must be GET or POST")
        object.__setattr__(self, "method", method)
        if self.auth is not None and (len(self.auth) != 2 or not all(self.auth)):
            raise ValueError("SRU HTTP basic auth requires a username and password")
        object.__setattr__(self, "headers", MappingProxyType(dict(self.headers)))


@dataclass(frozen=True)
class SRURecordProfile:
    """Record schema and optional payload parser."""

    name: str
    record_schema: str
    parser: Optional[SRURecordParser] = None
    parser_options: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name or not self.record_schema:
            raise ValueError("SRU record profile must define a name and record schema")
        if self.parser is not None and not callable(self.parser):
            raise ValueError("SRU record parser must be callable")
        options = dict(self.parser_options)
        if any(not isinstance(key, str) or not key for key in options):
            raise ValueError("Record parser option names must be non-empty strings")
        object.__setattr__(self, "parser_options", MappingProxyType(options))


@dataclass(frozen=True)
class SRUQueryProfile:
    """Named semantic indexes that can be used to build CQL queries."""

    indexes: Mapping[str, str]
    relations: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        indexes = dict(self.indexes)
        if any(not name or not value for name, value in indexes.items()):
            raise ValueError("SRU index names and CQL index expressions must not be empty")
        relations = dict(self.relations)
        if any(
            not name or not is_cql_relation(value)
            for name, value in relations.items()
        ):
            raise ValueError("Unsupported CQL relation in SRU query profile")
        object.__setattr__(self, "indexes", MappingProxyType(indexes))
        object.__setattr__(self, "relations", MappingProxyType(relations))


@dataclass(frozen=True)
class SRUProfile:
    """Provider-agnostic record, query, and response metadata profile."""

    name: str
    record: SRURecordProfile
    query: Optional[SRUQueryProfile] = None

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("SRU profile must define a name")


def is_cql_relation(value: str) -> bool:
    """Validate a CQL relation and optional slash-delimited modifiers."""
    if not isinstance(value, str):
        return False
    relation, *modifiers = value.split("/")
    return relation in _CQL_RELATIONS and all(
        _CQL_MODIFIER.fullmatch(modifier) is not None for modifier in modifiers
    )


def quote_cql_term(value: str) -> str:
    """Quote one CQL string literal, escaping backslashes and double quotes."""
    if not isinstance(value, str):
        raise TypeError("CQL search value must be a string")
    normalized = " ".join(value.split())
    if not normalized:
        raise ValueError("A CQL search value must not be empty")
    return '"' + normalized.replace("\\", "\\\\").replace('"', '\\"') + '"'
