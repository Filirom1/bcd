"""Declarative ABES Sudoc public Z39.50 profile (Bib-1 / UNIMARC)."""

import re
from dataclasses import replace

from async_z3950.providers.sudoc import (
    SUDOC_UNIMARC_PROFILE as _GENERIC_SUDOC_PROFILE,
)
from marc_records import parse_iso2709_record

from src.bcd_api.services._catalog_utils import normalize, score_match

from .query import ISSUE_STRIP_RE

_MIN_TEXT_MATCH_SCORE = 0.3
_PPN_PATTERN = re.compile(r"(?:^|/)(?:PPN)?(\d{8}[0-9X])/?$", re.IGNORECASE)


def _parse_sudoc_unimarc_record(data: bytes, *, encoding: str = "utf-8", **options):
    """Keep the Sudoc control number alongside the shared UNIMARC projection."""
    parser = _GENERIC_SUDOC_PROFILE.record.parser
    if parser is None:
        return None
    mapped = parser(data, encoding=encoding, **options)
    if not mapped:
        return mapped
    control_number = parse_iso2709_record(data, encoding=encoding).control_fields.get("001", "")
    match = _PPN_PATTERN.fullmatch(control_number.strip())
    if match:
        mapped["ppn"] = match.group(1)
    return mapped


def _rank_sudoc_title_results(records, title: str, author_lastname: str | None):
    """Keep Sudoc's confidence policy in BCD, not in the generic client."""
    ranked = []
    for record in records:
        score = score_match(
            title,
            author_lastname or "",
            record.get("title", ""),
            " ".join(record.get("authors", [])),
        )
        record["_confidence"] = "high" if score >= 0.75 else "low"
        record["_score"] = round(score, 3)
        ranked.append((score, record))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    if author_lastname is not None:
        if not ranked or ranked[0][0] < 0.45:
            return []
        return [ranked[0][1]]
    return [record for score, record in ranked if score >= _MIN_TEXT_MATCH_SCORE]


# ABES, Profil Z39.50 Sudoc (updated 2024-06-06), pp. 1-2.
def _normalize_title_query(value: str) -> str:
    return normalize(ISSUE_STRIP_RE.sub("", value or ""))


SUDOC_UNIMARC_PROFILE = replace(
    _GENERIC_SUDOC_PROFILE,
    record=replace(
        _GENERIC_SUDOC_PROFILE.record,
        parser=_parse_sudoc_unimarc_record,
        parser_options={
            **_GENERIC_SUDOC_PROFILE.record.parser_options,
            "book_medium_type": "Livre",
            "periodical_medium_type": "Périodique",
            "default_target_audience": "child",
        },
    ),
    query=replace(_GENERIC_SUDOC_PROFILE.query, query_normalizer=_normalize_title_query),
    catalog=replace(
        _GENERIC_SUDOC_PROFILE.catalog,
        result_ranker=_rank_sudoc_title_results,
    ),
)
