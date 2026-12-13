"""SRU protocol errors and diagnostics."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SRUDiagnostic:
    uri: str = ""
    message: str = ""
    details: str = ""

    @property
    def description(self) -> str:
        return ": ".join(part for part in (self.uri, self.details, self.message) if part)

    @property
    def retryable(self) -> bool:
        return self.uri.rstrip("/").endswith("/1/2")


class SRUError(RuntimeError):
    """Base error for an SRU request or response failure."""


class SRUResponseError(SRUError):
    """The server returned a malformed or unsuccessful SRU response."""


class SRUDiagnosticError(SRUResponseError):
    """The SRU response contains a protocol diagnostic."""

    def __init__(self, diagnostic: SRUDiagnostic) -> None:
        self.diagnostic = diagnostic
        message = diagnostic.description or "unspecified SRU diagnostic"
        super().__init__(f"SRU diagnostic: {message}")


class SRUTransientError(SRUDiagnosticError):
    """A retryable temporary-unavailable SRU diagnostic (diagnostic 1/2)."""
