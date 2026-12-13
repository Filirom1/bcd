"""French-language BnF field interpretation policies kept outside async-z3950."""

import re
from typing import Optional


def parse_author_statement(value: str) -> Optional[str]:
    """Extract a likely author from BnF/French responsibility statements."""
    patterns = (
        r"(?:une histoire (?:de|par))\s+(.+?)(?:\s*;|$)",
        r"(?:écrit (?:par))\s+(.+?)(?:\s*;|$)",
        r"(?:par)\s+(.+?)(?:\s*;|$)",
        r"(?:de)\s+(.+?)(?:\s*;|$)",
        r"(?:adaptation de)\s+(.+?)(?:\s*;|$)",
    )
    for pattern in patterns:
        match = re.search(pattern, value, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return value.strip() if len(value) < 50 else None


def parse_illustrator_statement(value: str) -> Optional[str]:
    """Extract an illustrator from a BnF/French responsibility statement."""
    match = re.search(r"(?:ill\.|illustré)\s*(?:par)?\s*(.+)", value, re.IGNORECASE)
    return match.group(1).strip() if match else None


def parse_binding_type(value: str) -> Optional[str]:
    """Map French BnF binding abbreviations to BCD's binding vocabulary."""
    return {
        "rel.": "hardcover",
        "relié": "hardcover",
        "cart.": "hardcover",
        "cartonné": "hardcover",
        "br.": "paperback",
        "broché": "paperback",
    }.get(value.lower().strip())


def has_illustrations(value: str) -> bool:
    """Interpret BnF French physical-description vocabulary."""
    return "ill" in value.lower()
