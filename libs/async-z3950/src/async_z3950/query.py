"""Typed query nodes for the Z39.50 Type-1 RPN subset used by clients."""

from dataclasses import dataclass
from typing import Literal, Optional, TypeAlias

from .ber import encode_oid

AND = "and"
OR = "or"
AND_NOT = "and-not"
BooleanOperator: TypeAlias = Literal["and", "or", "and-not"]
BOOLEAN_OPERATORS = frozenset({AND, OR, AND_NOT})


@dataclass(frozen=True)
class SearchTerm:
    value: str
    attributes: tuple[tuple[int, int], ...]
    attribute_set_oid: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.value or not self.value.strip():
            raise ValueError("A Z39.50 search term must not be empty")
        if any(
            len(attribute) != 2
            or any(not isinstance(value, int) or value < 0 for value in attribute)
            for attribute in self.attributes
        ):
            raise ValueError("Z39.50 search attributes must be non-negative integer pairs")
        if self.attribute_set_oid is not None:
            encode_oid(self.attribute_set_oid)


@dataclass(frozen=True)
class BooleanQuery:
    operator: BooleanOperator
    left: "Query"
    right: "Query"

    def __post_init__(self) -> None:
        if self.operator not in BOOLEAN_OPERATORS:
            raise ValueError(f"Unsupported Boolean operator: {self.operator!r}")


Query: TypeAlias = SearchTerm | BooleanQuery
