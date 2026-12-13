"""BnF UNIMARC mapping policy shared by the SRU and Z39.50 adapters."""

from typing import Optional

from marc_records import ISO2709Record, TextNormalizer, map_unimarc_bibliographic_record

from .ark import add_bnf_metadata
from .marc_policy import (
    has_illustrations,
    parse_author_statement,
    parse_binding_type,
    parse_illustrator_statement,
)


def map_bnf_unimarc_record(
    record: ISO2709Record,
    *,
    book_medium_type: str = "Livre",
    periodical_medium_type: str = "Périodique",
    default_target_audience: Optional[str] = "child",
    text_normalizer: TextNormalizer | None = None,
) -> Optional[dict]:
    """Map one parsed BnF UNIMARC record and attach shared provider metadata."""
    mapped = map_unimarc_bibliographic_record(
        record,
        book_medium_type=book_medium_type,
        periodical_medium_type=periodical_medium_type,
        default_target_audience=default_target_audience,
        binding_type_parser=parse_binding_type,
        author_statement_parser=parse_author_statement,
        illustrator_statement_parser=parse_illustrator_statement,
        illustration_detector=has_illustrations,
        text_normalizer=text_normalizer,
    )
    return add_bnf_metadata(record, mapped, country_code_is_iso=True)
