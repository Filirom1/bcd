"""Independent ISBN utility tests."""

import pytest
from marc_records import (
    canonical_isbn,
    extract_isbns,
    isbn_search_forms,
    normalize_isbns,
)


def test_normalize_isbns_handles_prefix_format_duplicates_and_tolerant_invalids():
    assert normalize_isbns([" ISBN:978-2-0706-1275-8 ", "9782070612758"]) == ["9782070612758"]
    assert normalize_isbns(["bad", "9782070612758"], strict=False) == ["9782070612758"]
    with pytest.raises(ValueError, match="iterable"):
        normalize_isbns("9782070612758")
    with pytest.raises(ValueError, match="Invalid ISBN"):
        normalize_isbns(["bad"])


def test_normalize_isbns_rejects_invalid_checksums_consistently_with_extraction():
    with pytest.raises(ValueError, match="Invalid ISBN"):
        normalize_isbns(["9782070612759"])

    assert normalize_isbns(["9782070612759", "9782070612758"], strict=False) == [
        "9782070612758"
    ]


def test_extract_isbns_canonicalizes_qualified_repeated_values_and_deduplicates():
    assert extract_isbns(
        [
            "9780747568971 (U.K.)",
            "0747568979 (U.K.)",
            "9781582348261 (U.S.)",
            "158234826X : $21.95",
            "no identifier",
        ]
    ) == ["9780747568971", "9781582348261"]
    assert extract_isbns(["9782070612759", "2070612758"]) == []


def test_isbn_conversion_forms_and_canonical_value():
    assert isbn_search_forms("2070612759") == ["2070612759", "9782070612758"]
    assert isbn_search_forms("9782070612758") == ["9782070612758", "2070612759"]
    assert isbn_search_forms("9791090636071") == ["9791090636071"]
    assert canonical_isbn("2070612759") == "9782070612758"
    assert canonical_isbn("not-an-isbn") is None
