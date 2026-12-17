"""SPARQL protocol errors."""


class SparqlError(RuntimeError):
    """Base error for a SPARQL request or response failure."""


class SparqlResponseError(SparqlError):
    """The endpoint returned an unsuccessful or malformed response."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class SparqlTransportError(SparqlError):
    """The SPARQL endpoint could not be reached after transport retries."""
