"""Helpers for generating deterministic, checksum-valid ISBN fixtures."""


def valid_isbn13(seed: int) -> str:
    """Build a unique ISBN-13 from a numeric seed."""
    body = f"978000000{seed:03d}"
    checksum = (
        10
        - sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(body)) % 10
    ) % 10
    return f"{body}{checksum}"
