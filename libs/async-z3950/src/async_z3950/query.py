"""Typed query nodes for the Z39.50 Type-1 RPN subset used by clients."""

from dataclasses import dataclass
from typing import Literal, TypeAlias


@dataclass(frozen=True)
class SearchTerm:
    value: str
    attributes: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class BooleanQuery:
    operator: Literal["and", "or"]
    left: "Query"
    right: "Query"


Query: TypeAlias = SearchTerm | BooleanQuery
