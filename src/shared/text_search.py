"""Shared text normalization for searchable metadata."""

import unicodedata


def fold_search_accents(value: str) -> str:
    """Case-fold and remove accents while preserving the original spacing."""
    decomposed = unicodedata.normalize("NFD", value.casefold())
    unaccented = "".join(
        character for character in decomposed if unicodedata.category(character) != "Mn"
    )
    return unaccented.replace("œ", "oe").replace("æ", "ae")


def normalize_search_text(value: str | None) -> str:
    """Normalize free text for case- and accent-insensitive token matching."""
    compatible = unicodedata.normalize("NFKD", value or "")
    return " ".join(fold_search_accents(compatible).split())


def normalize_exact_text(value: str | None) -> str:
    """Normalize Unicode and whitespace while preserving case and accents."""
    return " ".join(unicodedata.normalize("NFKC", value or "").split())
