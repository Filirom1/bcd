"""Errors exposed by the asynchronous Z39.50 client."""


class Z3950Error(RuntimeError):
    """A transport, protocol, or server error."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
