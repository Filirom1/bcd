"""Known public SPARQL endpoint profiles."""

from .bnf import BNF_PROFILE, BNF_TARGET
from .wikidata import WIKIDATA_PROFILE, WIKIDATA_TARGET

SPARQL_PROVIDER_PROFILES = {
    "bnf": (BNF_PROFILE, BNF_TARGET),
    "wikidata": (WIKIDATA_PROFILE, WIKIDATA_TARGET),
}

__all__ = [
    "BNF_PROFILE",
    "BNF_TARGET",
    "SPARQL_PROVIDER_PROFILES",
    "WIKIDATA_PROFILE",
    "WIKIDATA_TARGET",
]
