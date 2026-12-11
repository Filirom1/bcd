"""ASN.1 BER messages for the small Z39.50 Type-1 client subset."""

from dataclasses import dataclass

from .ber import (
    BERError,
    Element,
    context,
    decode_boolean,
    decode_integer,
    encode_bit_string,
    encode_integer,
    encode_oid,
    encode_tlv,
    parse_element,
    sequence,
)
from .errors import Z3950Error
from .query import BooleanQuery, Query, SearchTerm

_BIB1 = "1.2.840.10003.3.1"
_INTERMARC = "1.2.840.10003.5.2"
DEFAULT_RESULT_SET = "1"


@dataclass(frozen=True)
class SearchResult:
    hit_count: int


@dataclass(frozen=True)
class PresentResult:
    records: tuple[bytes, ...]
    returned_count: int
    next_position: int


def encode_initialize_request(authentication: str) -> bytes:
    if not authentication or any(not " " <= char <= "~" for char in authentication):
        raise ValueError("Open authentication must be a non-empty VisibleString")
    open_authentication = encode_tlv(
        0,
        False,
        26,
        authentication.encode("ascii"),
    )
    fields = (
        context(3, encode_bit_string({0, 1, 2})),
        context(4, encode_bit_string({0, 1, 14})),
        context(5, encode_integer(1_048_576)),
        context(6, encode_integer(1_048_576)),
        context(7, open_authentication, constructed=True),
        context(111, b"async-z3950", constructed=False),
        context(112, b"0.1.0", constructed=False),
    )
    return encode_tlv(2, True, 20, b"".join(fields))


def decode_initialize_response(data: bytes) -> None:
    response = _decode_apdu(data, 21, "InitializeResponse")
    result = _required(response.children(), 2, 12, "initialization result")
    if not decode_boolean(result):
        raise Z3950Error("Z39.50 server rejected initialization")


def encode_search_request(
    query: Query, database: str, result_set: str = DEFAULT_RESULT_SET
) -> bytes:
    search_fields = (
        context(13, encode_integer(0)),
        context(14, encode_integer(1)),
        context(15, encode_integer(0)),
        context(16, b"\xff"),
        context(17, result_set.encode("utf-8")),
        context(
            18,
            context(105, database.encode("utf-8")),
            constructed=True,
        ),
        context(
            21,
            context(
                1,
                encode_tlv(0, False, 6, encode_oid(_BIB1)) + _encode_rpn(query),
                constructed=True,
            ),
            constructed=True,
        ),
    )
    return encode_tlv(2, True, 22, b"".join(search_fields))


def decode_search_response(data: bytes) -> SearchResult:
    response = _decode_apdu(data, 23, "SearchResponse")
    fields = response.children()
    status = _required(fields, 2, 22, "search status")
    hit_count = _required(fields, 2, 23, "result count")
    if not decode_boolean(status):
        raise _diagnostic_error(fields, "Z39.50 search failed")
    result_count = decode_integer(hit_count)
    if result_count < 0:
        raise Z3950Error("Z39.50 server returned a negative result count")
    return SearchResult(result_count)


def encode_present_request(
    result_set: str, start: int, count: int, element_set: str = "F"
) -> bytes:
    if start < 1 or count < 1:
        raise ValueError("Present start and count must be positive")
    simple_element_set = context(0, element_set.encode("utf-8"))
    fields = (
        context(31, result_set.encode("utf-8")),
        context(30, encode_integer(start)),
        context(29, encode_integer(count)),
        context(19, simple_element_set, constructed=True),
        context(104, encode_oid(_INTERMARC)),
    )
    return encode_tlv(2, True, 24, b"".join(fields))


def encode_close_request() -> bytes:
    return encode_tlv(2, True, 48, context(211, encode_integer(0)))


def decode_close_response(data: bytes) -> None:
    response = _decode_apdu(data, 48, "CloseResponse")
    decode_integer(_required(response.children(), 2, 211, "close reason"))


def decode_present_response(data: bytes) -> PresentResult:
    response = _decode_apdu(data, 25, "PresentResponse")
    fields = response.children()
    returned = decode_integer(_required(fields, 2, 24, "number of records returned"))
    next_position = decode_integer(_required(fields, 2, 25, "next result-set position"))
    status = decode_integer(_required(fields, 2, 27, "present status"))
    if status not in (0, 1, 2, 3, 4):
        raise _diagnostic_error(fields, f"Z39.50 present failed with status {status}")
    records_element = _find(fields, 2, 28)
    records = _decode_records(records_element) if records_element else ()
    if returned < 0 or next_position < 0:
        raise Z3950Error("Z39.50 server returned invalid PresentResponse positions")
    return PresentResult(records, returned, next_position)


def _encode_rpn(query: Query) -> bytes:
    if isinstance(query, SearchTerm):
        attributes = b"".join(
            sequence(
                context(120, encode_integer(attribute_type)),
                context(121, encode_integer(attribute_value)),
            )
            for attribute_type, attribute_value in query.attributes
        )
        attribute_list = context(44, attributes, constructed=True)
        attributes_plus_term = context(
            102,
            attribute_list + context(45, query.value.encode("utf-8")),
            constructed=True,
        )
        return context(0, attributes_plus_term, constructed=True)

    if isinstance(query, BooleanQuery):
        operator_number = 0 if query.operator == "and" else 1
        operator = context(46, context(operator_number, b""), constructed=True)
        return context(
            1,
            _encode_rpn(query.left) + _encode_rpn(query.right) + operator,
            constructed=True,
        )

    raise TypeError(f"Unsupported Z39.50 query node: {type(query).__name__}")


def _decode_records(records_element: Element) -> tuple[bytes, ...]:
    records = []
    for name_plus_record in records_element.children():
        if name_plus_record.tag_class != 0 or name_plus_record.tag_number != 16:
            raise Z3950Error("Z39.50 returned an invalid NamePlusRecord")
        record_choice = _find(name_plus_record.children(), 2, 1)
        if record_choice is None:
            raise Z3950Error("Z39.50 NamePlusRecord did not contain a record")
        if not record_choice.constructed:
            raise Z3950Error("Z39.50 record choice was not constructed")
        alternatives = record_choice.children()
        if len(alternatives) != 1:
            raise Z3950Error("Z39.50 returned an ambiguous record choice")
        selected = alternatives[0]
        if selected.tag_class == 2 and selected.tag_number == 2:
            continue
        if selected.tag_class != 2 or selected.tag_number != 1 or not selected.constructed:
            raise Z3950Error("Z39.50 returned an unsupported record encoding")

        external_elements = selected.children()
        if (
            len(external_elements) != 1
            or external_elements[0].tag_class != 0
            or external_elements[0].tag_number != 8
            or not external_elements[0].constructed
        ):
            raise Z3950Error("Z39.50 record did not contain an EXTERNAL value")
        external_parts = external_elements[0].children()
        if not external_parts or (
            external_parts[0].tag_class,
            external_parts[0].tag_number,
            external_parts[0].constructed,
            external_parts[0].value,
        ) != (0, 6, False, encode_oid(_INTERMARC)):
            raise Z3950Error("Z39.50 record did not use the INTERMARC syntax")
        octet_aligned = _find(external_parts, 2, 1)
        if octet_aligned is None or octet_aligned.constructed:
            raise Z3950Error("Z39.50 record did not use an octet-aligned INTERMARC encoding")
        records.append(octet_aligned.value)
    return tuple(records)


def _decode_apdu(data: bytes, expected_tag: int, description: str) -> Element:
    try:
        element = parse_element(data)
    except BERError as exc:
        raise Z3950Error(f"Malformed Z39.50 {description}") from exc
    if element.tag_class != 2 or element.tag_number != expected_tag or not element.constructed:
        raise Z3950Error(f"Expected Z39.50 {description}")
    return element


def _find(elements: list[Element], tag_class: int, tag_number: int) -> Element | None:
    return next(
        (
            element
            for element in elements
            if element.tag_class == tag_class and element.tag_number == tag_number
        ),
        None,
    )


def _required(
    elements: list[Element], tag_class: int, tag_number: int, description: str
) -> Element:
    element = _find(elements, tag_class, tag_number)
    if element is None:
        raise Z3950Error(f"Z39.50 response omitted {description}")
    return element


def _diagnostic_error(fields: list[Element], fallback: str) -> Z3950Error:
    diagnostic = _find(fields, 2, 130)
    if diagnostic is None:
        records = _find(fields, 2, 28)
        if records is not None:
            diagnostic = _find(records.children(), 2, 130)
    if diagnostic is None:
        return Z3950Error(fallback)
    try:
        details = diagnostic.children()
        code = decode_integer(details[1])
        info = details[2].value.decode("utf-8", errors="replace")
    except (BERError, IndexError, ValueError):
        return Z3950Error(fallback)
    suffix = f" ({code})"
    if info:
        suffix += f": {info}"
    return Z3950Error(fallback + suffix)
