"""Language-neutral similarity primitive tests."""

import pytest
from async_z3950.similarity import score_match, token_overlap


def test_similarity_has_no_implicit_language_stopwords():
    assert token_overlap("le", "le") == 1.0
    assert token_overlap("le", "les") == 0.0


def test_callers_can_supply_language_specific_stopwords_explicitly():
    assert token_overlap("le chat", "le chien") == 0.5
    assert token_overlap("le chat", "le chien", stopwords={"le"}) == 0.0
    assert score_match("le chat", "", "le chat", "", stopwords={"le"}) == pytest.approx(0.925)
