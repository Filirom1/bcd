"""Backward-compatible facade for the import service."""

from .catalog.import_ import (
    DublinCoreColumns,
    ImportResult,
    _normalize_isbn,
)

__all__ = [
    "DublinCoreColumns",
    "ImportResult",
    "_normalize_isbn",
]
