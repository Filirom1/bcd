"""BnF-specific error and diagnostic policy for its Z39.50 adapter."""

from async_z3950 import Z3950Error, describe_z3950_error


class BNFZ3950Error(Z3950Error):
    """A BnF Z39.50 profile, response, or bibliographic record is invalid."""


def _describe_z3950_error(error: BaseException) -> str:
    """Keep the historical BnF helper name while using the shared description."""
    return describe_z3950_error(error)
