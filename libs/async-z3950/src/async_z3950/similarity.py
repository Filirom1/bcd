"""Language-neutral token similarity helpers for catalogue candidates."""

import re
import unicodedata
from collections.abc import Iterable


def normalize_text(value: str) -> str:
    """Lowercase and remove accents/punctuation for approximate matching."""
    value = unicodedata.normalize("NFD", (value or "").lower())
    value = "".join(character for character in value if unicodedata.category(character) != "Mn")
    value = re.sub(r"[^\w\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def token_overlap(left: str, right: str, *, stopwords: Iterable[str] = ()) -> float:
    """Fraction of tokens in ``left`` also present in ``right``.

    No language-specific stopwords are assumed. A caller may provide a
    provider/application vocabulary explicitly.
    """
    ignored = {normalize_text(word) for word in stopwords}
    left_tokens = set(normalize_text(left).split()) - ignored
    right_tokens = set(normalize_text(right).split()) - ignored
    if not left_tokens:
        return 0.5
    return len(left_tokens & right_tokens) / len(left_tokens)


def score_match(
    original_title: str,
    original_author: str,
    found_title: str,
    found_authors: str,
    *,
    stopwords: Iterable[str] = (),
) -> float:
    """Combine title and author token overlap into a score from zero to one."""
    title_score = token_overlap(original_title, found_title, stopwords=stopwords)
    author_score = (
        token_overlap(original_author, found_authors, stopwords=stopwords)
        if original_author
        else 0.5
    )
    if title_score >= 1.0:
        return title_score * 0.85 + author_score * 0.15
    return title_score * 0.65 + author_score * 0.35
