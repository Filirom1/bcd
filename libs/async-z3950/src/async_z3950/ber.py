"""Small, strict BER codec for the Z39.50 messages used by this client."""

from dataclasses import dataclass


class BERError(ValueError):
    """Malformed or unsupported BER data."""


@dataclass(frozen=True)
class Element:
    tag_class: int
    tag_number: int
    constructed: bool
    value: bytes

    def children(self) -> list["Element"]:
        if not self.constructed:
            raise BERError("Primitive BER element has no children")
        return parse_elements(self.value)


def encode_tlv(tag_class: int, constructed: bool, tag_number: int, value: bytes) -> bytes:
    if not 0 <= tag_class <= 3 or tag_number < 0:
        raise ValueError("Invalid BER tag")
    first = (tag_class << 6) | (0x20 if constructed else 0)
    if tag_number < 31:
        tag = bytes((first | tag_number,))
    else:
        encoded_number = bytearray((tag_number & 0x7F,))
        tag_number >>= 7
        while tag_number:
            encoded_number.insert(0, (tag_number & 0x7F) | 0x80)
            tag_number >>= 7
        tag = bytes((first | 0x1F,)) + bytes(encoded_number)
    return tag + encode_length(len(value)) + value


def encode_length(length: int) -> bytes:
    if length < 0:
        raise ValueError("BER length must be non-negative")
    if length < 0x80:
        return bytes((length,))
    encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes((0x80 | len(encoded),)) + encoded


def encode_integer(value: int) -> bytes:
    size = 1
    while not -(1 << (size * 8 - 1)) <= value < (1 << (size * 8 - 1)):
        size += 1
    return value.to_bytes(size, "big", signed=True)


def encode_oid(value: str) -> bytes:
    try:
        arcs = [int(arc) for arc in value.split(".")]
    except ValueError as exc:
        raise ValueError(f"Invalid object identifier: {value!r}") from exc
    if (
        len(arcs) < 2
        or arcs[0] not in (0, 1, 2)
        or arcs[1] < 0
        or (arcs[0] < 2 and arcs[1] > 39)
        or any(arc < 0 for arc in arcs[2:])
    ):
        raise ValueError(f"Invalid object identifier: {value!r}")

    encoded = bytearray()
    for arc in (40 * arcs[0] + arcs[1], *arcs[2:]):
        digits = [arc & 0x7F]
        arc >>= 7
        while arc:
            digits.insert(0, (arc & 0x7F) | 0x80)
            arc >>= 7
        encoded.extend(digits)
    return bytes(encoded)


def encode_bit_string(bit_numbers: set[int]) -> bytes:
    if any(bit < 0 for bit in bit_numbers):
        raise ValueError("BIT STRING bit numbers must be non-negative")
    if not bit_numbers:
        return b"\x00"
    bit_length = max(bit_numbers) + 1
    byte_count = (bit_length + 7) // 8
    unused_bits = byte_count * 8 - bit_length
    payload = bytearray(byte_count)
    for bit in bit_numbers:
        payload[bit // 8] |= 1 << (7 - bit % 8)
    return bytes((unused_bits,)) + bytes(payload)


def context(tag_number: int, value: bytes, *, constructed: bool = False) -> bytes:
    return encode_tlv(2, constructed, tag_number, value)


def sequence(*values: bytes) -> bytes:
    return encode_tlv(0, True, 16, b"".join(values))


def parse_elements(data: bytes) -> list[Element]:
    elements = []
    offset = 0
    while offset < len(data):
        element, offset = _parse_element(data, offset)
        elements.append(element)
    return elements


def parse_element(data: bytes) -> Element:
    element, offset = _parse_element(data, 0)
    if offset != len(data):
        raise BERError("Trailing bytes after BER element")
    return element


def decode_integer(element: Element) -> int:
    if element.constructed or not element.value:
        raise BERError("Invalid BER INTEGER")
    return int.from_bytes(element.value, "big", signed=True)


def decode_boolean(element: Element) -> bool:
    if element.constructed or len(element.value) != 1:
        raise BERError("Invalid BER BOOLEAN")
    return element.value != b"\x00"


def _parse_element(data: bytes, offset: int, depth: int = 0) -> tuple[Element, int]:
    if depth > 64:
        raise BERError("BER nesting is too deep")
    if offset >= len(data):
        raise BERError("Missing BER tag")
    first = data[offset]
    offset += 1
    tag_class = first >> 6
    constructed = bool(first & 0x20)
    tag_number = first & 0x1F
    if tag_number == 0x1F:
        tag_number = 0
        for _ in range(6):
            if offset >= len(data):
                raise BERError("Truncated high-tag BER identifier")
            octet = data[offset]
            offset += 1
            tag_number = (tag_number << 7) | (octet & 0x7F)
            if not octet & 0x80:
                break
        else:
            raise BERError("BER tag number is too large")

    if offset >= len(data):
        raise BERError("Missing BER length")
    first_length = data[offset]
    offset += 1
    if first_length < 0x80:
        length = first_length
    else:
        length_octets = first_length & 0x7F
        if length_octets == 0:
            if not constructed:
                raise BERError("Primitive BER elements cannot use indefinite lengths")
            value_start = offset
            while True:
                if offset + 2 > len(data):
                    raise BERError("Truncated BER end-of-contents marker")
                if data[offset : offset + 2] == b"\x00\x00":
                    return (
                        Element(tag_class, tag_number, constructed, data[value_start:offset]),
                        offset + 2,
                    )
                _, offset = _parse_element(data, offset, depth + 1)
        if length_octets > 4 or offset + length_octets > len(data):
            raise BERError("Invalid BER length")
        length = int.from_bytes(data[offset : offset + length_octets], "big")
        offset += length_octets

    end = offset + length
    if end > len(data):
        raise BERError("Truncated BER value")
    return Element(tag_class, tag_number, constructed, data[offset:end]), end
