"""Declarative ABES Sudoc public Z39.50 profile (Bib-1 / UNIMARC)."""

import re
import unicodedata

from async_z3950 import (
    UNIMARC_RECORD_SYNTAX_OID,
    Z3950CatalogPolicy,
    Z3950Profile,
    Z3950QueryProfile,
    Z3950RecordProfile,
    parse_unimarc_iso2709,
)

from .._catalog_utils import normalize, score_match
from .sudoc import _ISSUE_STRIP_RE

_MIN_TEXT_MATCH_SCORE = 0.3
_SUDOC_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_SUDOC_ESCAPED_NONFILING_RE = re.compile(r"\[xc2\]\[x(?:98|9c)\]", re.IGNORECASE)


def _normalize_sudoc_unimarc_text(value: str) -> str:
    """Remove ABES non-filing markers and normalize Unicode text."""
    value = _SUDOC_ESCAPED_NONFILING_RE.sub("", value)
    value = value.replace("\x98", "").replace("\x9c", "")
    value = _SUDOC_CONTROL_RE.sub(" ", value)
    return unicodedata.normalize("NFC", value).strip()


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
    return normalize(_ISSUE_STRIP_RE.sub("", value or ""))


SUDOC_UNIMARC_PROFILE = Z3950Profile(
    name="sudoc-unimarc",
    protocol_label="z3950-sudoc",
    record=Z3950RecordProfile(
        syntax_oid=UNIMARC_RECORD_SYNTAX_OID,
        element_set="F",
        encoding="utf-8",
        parser=parse_unimarc_iso2709,
        parser_options={
            "book_medium_type": "Livre",
            "periodical_medium_type": "Périodique",
            "default_target_audience": "child",
            "text_normalizer": _normalize_sudoc_unimarc_text,
        },
    ),
    query=Z3950QueryProfile(
        index_attributes={
            "title": ((1, 4), (4, 2)),
            "isbn": ((1, 7),),
            "issn": ((1, 8),),
            "ppn": ((1, 12),),
            "author": ((1, 1003), (4, 1)),
        },
        title_search_mode="and_words",
        author_search_mode="first_word",
        max_title_terms=4,
        query_normalizer=_normalize_title_query,
    ),
    catalog=Z3950CatalogPolicy(source_name="sudoc", result_ranker=_rank_sudoc_title_results),
)
