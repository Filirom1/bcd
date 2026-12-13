"""BnF-specific error and diagnostic policy for its Z39.50 adapter."""

from async_z3950 import Z3950Error


class BNFZ3950Error(Z3950Error):
    """A BnF Z39.50 profile, response, or bibliographic record is invalid."""
