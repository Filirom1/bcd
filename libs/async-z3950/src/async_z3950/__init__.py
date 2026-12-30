"""Async Z39.50 transport, query, and provider profile APIs."""

from .catalog import AsyncZ3950CatalogClient
from .client import AsyncZ3950Client
from .connection import AsyncZ3950Connection
from .errors import Z3950Error, describe_z3950_error
from .marc21 import MARC21_PROFILE
from .profile import (
    Bib1Attributes,
    RecordParser,
    Z3950CatalogPolicy,
    Z3950Profile,
    Z3950QueryProfile,
    Z3950RecordProfile,
    Z3950TargetConfig,
)
from .providers import (
    BNF_INTERMARC_PROFILE,
    BNF_PROFILE_INDEX_ATTRIBUTES,
    BNF_UNIMARC_PROFILE,
    SUDOC_PROFILE_INDEX_ATTRIBUTES,
    SUDOC_UNIMARC_PROFILE,
    BNFSearchIndex,
    SudocSearchIndex,
    normalize_bnf_intermarc_leader,
    normalize_sudoc_unimarc_text,
    parse_bnf_intermarc_authority_iso2709,
    parse_bnf_intermarc_bibliographic_iso2709,
)
from .query import AND, AND_NOT, OR, BooleanOperator, BooleanQuery, Query, SearchTerm
from .version import __version__

__all__ = [
    "AsyncZ3950CatalogClient",
    "AsyncZ3950Client",
    "AsyncZ3950Connection",
    "AND",
    "AND_NOT",
    "OR",
    "Bib1Attributes",
    "BooleanOperator",
    "BooleanQuery",
    "BNF_INTERMARC_PROFILE",
    "BNF_PROFILE_INDEX_ATTRIBUTES",
    "BNF_UNIMARC_PROFILE",
    "BNFSearchIndex",
    "MARC21_PROFILE",
    "Query",
    "RecordParser",
    "SearchTerm",
    "SUDOC_PROFILE_INDEX_ATTRIBUTES",
    "SUDOC_UNIMARC_PROFILE",
    "SudocSearchIndex",
    "Z3950Error",
    "Z3950CatalogPolicy",
    "Z3950Profile",
    "Z3950QueryProfile",
    "Z3950RecordProfile",
    "Z3950TargetConfig",
    "__version__",
    "describe_z3950_error",
    "normalize_sudoc_unimarc_text",
    "normalize_bnf_intermarc_leader",
    "parse_bnf_intermarc_authority_iso2709",
    "parse_bnf_intermarc_bibliographic_iso2709",
]
