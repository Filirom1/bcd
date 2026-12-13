"""Errors and diagnostic helpers exposed by the asynchronous Z39.50 client."""

import asyncio


def describe_z3950_error(error: BaseException) -> str:
    """Describe the most useful cause from a nested Z39.50 connection error."""
    causes = []
    seen = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        causes.append(current)
        current = current.__cause__

    cause = next((item for item in causes if isinstance(item, TimeoutError)), None)
    if cause is None:
        cause = next(
            (item for item in reversed(causes) if not isinstance(item, asyncio.CancelledError)),
            causes[-1],
        )
    detail = str(cause).strip() or repr(cause)
    return f"{type(cause).__name__}: {detail}"


class Z3950Error(RuntimeError):
    """A transport, protocol, or server error."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
