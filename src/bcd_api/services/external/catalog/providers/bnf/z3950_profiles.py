"""BCD policy overlays on reusable BnF Z39.50 provider profiles."""

from dataclasses import replace

from async_z3950 import Z3950Profile
from async_z3950.providers.bnf import (
    BNF_AUTHORITY_INDEXES as _BNF_AUTHORITY_INDEXES,
)
from async_z3950.providers.bnf import (
    BNF_INTERMARC_PROFILE as _GENERIC_BNF_INTERMARC_PROFILE,
)
from async_z3950.providers.bnf import (
    BNF_PROFILE_INDEX_ATTRIBUTES,
    BNFSearchIndex,
)
from async_z3950.providers.bnf import (
    BNF_UNIMARC_PROFILE as _GENERIC_BNF_UNIMARC_PROFILE,
)
from async_z3950.providers.bnf import (
    MAX_ISBN_BULK_BATCH_SIZE as _MAX_ISBN_BATCH_SIZE,
)

from .z3950_records import (
    parse_bnf_intermarc_authority_iso2709,
    parse_bnf_intermarc_iso2709,
    parse_bnf_unimarc_authority_iso2709,
    parse_bnf_unimarc_iso2709,
)

__all__ = [
    "_BNF_AUTHORITY_INDEXES",
    "_MATERIAL_TYPES",
    "_MAX_ISBN_BATCH_SIZE",
    "BNF_INTERMARC_PROFILE",
    "BNF_PROFILE_INDEX_ATTRIBUTES",
    "BNF_UNIMARC_PROFILE",
    "BNFSearchIndex",
]

_MAX_ISBN_BATCH = _GENERIC_BNF_INTERMARC_PROFILE.catalog.isbn_query_batch_limit
_MATERIAL_TYPES = frozenset({"am", "as", "c", "d", "e", "f", "j", "i", "g", "m", "l", "k"})
_BNF_RECORD_PARSER_OPTIONS = {
    "book_medium_type": "Livre",
    "periodical_medium_type": "Périodique",
    "default_target_audience": "child",
}


def _with_bcd_record_policy(
    generic_profile: Z3950Profile, *, parser, authority_parser
) -> Z3950Profile:
    return replace(
        generic_profile,
        record=replace(
            generic_profile.record,
            parser=parser,
            authority_parser=authority_parser,
            parser_options=_BNF_RECORD_PARSER_OPTIONS,
        ),
    )


BNF_INTERMARC_PROFILE = _with_bcd_record_policy(
    _GENERIC_BNF_INTERMARC_PROFILE,
    parser=parse_bnf_intermarc_iso2709,
    authority_parser=parse_bnf_intermarc_authority_iso2709,
)
BNF_UNIMARC_PROFILE = _with_bcd_record_policy(
    _GENERIC_BNF_UNIMARC_PROFILE,
    parser=parse_bnf_unimarc_iso2709,
    authority_parser=parse_bnf_unimarc_authority_iso2709,
)
