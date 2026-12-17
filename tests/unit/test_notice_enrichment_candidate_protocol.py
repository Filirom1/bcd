import pytest
from pydantic import ValidationError

from src.bcd_api.schemas.notice_enrichment import NoticeEnrichmentCandidate


def test_notice_candidate_accepts_sudoc_z3950_protocol_provenance():
    candidate = NoticeEnrichmentCandidate(
        candidate_id="sudoc:ppn:1",
        title="A book",
        source="sudoc",
        catalog_protocol="z3950-sudoc",
        field_count=0,
    )

    assert candidate.catalog_protocol == "z3950-sudoc"


def test_notice_candidate_accepts_a_future_provider_z3950_protocol_label():
    candidate = NoticeEnrichmentCandidate(
        candidate_id="future-library:1",
        title="A book",
        source="sudoc",
        catalog_protocol="z3950-future-library-unimarc",
        field_count=0,
    )

    assert candidate.catalog_protocol == "z3950-future-library-unimarc"


def test_notice_candidate_rejects_an_unknown_protocol_family():
    with pytest.raises(ValidationError):
        NoticeEnrichmentCandidate(
            candidate_id="sudoc:1",
            title="A book",
            source="sudoc",
            catalog_protocol="http-xml",
            field_count=0,
        )


def test_notice_candidate_accepts_bnf_unimarc_protocol_provenance():
    candidate = NoticeEnrichmentCandidate(
        candidate_id="bnf:unimarc:1",
        title="A book",
        source="bnf",
        catalog_protocol="z3950-unimarc",
        field_count=0,
    )

    assert candidate.catalog_protocol == "z3950-unimarc"


def test_notice_candidate_accepts_sparql_protocol_provenance():
    candidate = NoticeEnrichmentCandidate(
        candidate_id="wikidata:title-author:1",
        title="Harry Potter et la Chambre des Secrets",
        title_language="fr",
        source="wikidata",
        catalog_protocol="sparql",
        field_count=0,
    )

    assert candidate.catalog_protocol == "sparql"
    assert candidate.title_language == "fr"
