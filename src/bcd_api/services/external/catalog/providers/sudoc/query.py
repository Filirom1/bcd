"""SUDOC-specific title query normalization helpers."""

import re

ISSUE_STRIP_RE = re.compile(
    r"\s*(?:n[°o]?\s*\d+|num[eé]ro\s*\d+|vol\.\s*\d+|fascicule\s*\d+|\d{4}/\d+).*$",
    re.IGNORECASE,
)
