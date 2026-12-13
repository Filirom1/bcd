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
from .query import AND, AND_NOT, OR, BooleanQuery, Query, SearchTerm
from .version import __version__

BIB1_OID = "1.2.840.10003.3.1"
DEFAULT_RESULT_SET = "1"


@dataclass(frozen=True)
class SearchResult:
    hit_count: int


@dataclass(frozen=True)
class RecordDiagnostic:
    position: int
    reason: str
    condition: int | None = None
    addinfo: str | None = None

    @property
    def message(self) -> str:
        detail = self.reason
        if self.condition is not None:
            detail += f" (diagnostic {self.condition})"
        if self.addinfo:
            detail += f": {self.addinfo}"
        return detail


@dataclass(frozen=True)
class PresentResult:
    records: tuple[bytes, ...]
    returned_count: int
    next_position: int
    diagnostics: tuple[RecordDiagnostic, ...] = ()


def encode_initialize_request(
    authentication: str | None = None,
    *,
    user_id: str | None = None,
    group_id: str | None = None,
    password: str | None = None,
    preferred_message_size: int = 16 * 1024 * 1024,
    maximum_record_size: int = 16 * 1024 * 1024,
) -> bytes:
    if not 1 <= preferred_message_size <= 2**31 - 1:
        raise ValueError("preferred_message_size must be a positive 31-bit integer")
    if not 1 <= maximum_record_size <= 2**31 - 1:
        raise ValueError("maximum_record_size must be a positive 31-bit integer")
    idpass_values = (user_id, group_id, password)
    if any(
        value is not None and (not isinstance(value, str) or not value)
        for value in idpass_values
    ):
        raise ValueError("idPass credentials, when provided, must be non-empty strings")
    if authentication is not None and any(value is not None for value in idpass_values):
        raise ValueError("Open authentication and idPass authentication are mutually exclusive")
    fields = [
        context(3, encode_bit_string({0, 1, 2})),
        context(4, encode_bit_string({0, 1, 14})),
        context(5, encode_integer(preferred_message_size)),
        context(6, encode_integer(maximum_record_size)),
    ]
    if authentication is not None:
        if not authentication or any(not " " <= char <= "~" for char in authentication):
            raise ValueError("Open authentication must be a non-empty VisibleString")
        open_authentication = encode_tlv(0, False, 26, authentication.encode("ascii"))
        fields.append(context(7, open_authentication, constructed=True))
    elif any(value is not None for value in idpass_values):
        credentials = b"".join(
            context(tag, value.encode("utf-8"))
            for tag, value in enumerate(idpass_values)
            if value is not None
        )
        fields.append(context(7, context(1, credentials, constructed=True), constructed=True))
    fields.extend(
        [
            context(111, b"async-z3950", constructed=False),
            context(112, __version__.encode("ascii"), constructed=False),
        ]
    )
    return encode_tlv(2, True, 20, b"".join(fields))


def decode_initialize_response(data: bytes) -> None:
    response = _decode_apdu(data, 21, "InitializeResponse")
    result = _required(response.children(), 2, 12, "initialization result")
    if not decode_boolean(result):
        raise Z3950Error("Z39.50 server rejected initialization")


def encode_search_request(
    query: Query,
    database: str,
    result_set: str = DEFAULT_RESULT_SET,
    *,
    attribute_set_oid: str = BIB1_OID,
    query_encoding: str = "utf-8",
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
                encode_tlv(0, False, 6, encode_oid(attribute_set_oid))
                + _encode_rpn(query, term_encoding=query_encoding),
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
    result_set: str,
    start: int,
    count: int,
    element_set: str = "F",
    *,
    record_syntax_oid: str | None = None,
) -> bytes:
    if start < 1 or count < 1:
        raise ValueError("Present start and count must be positive")
    simple_element_set = context(0, element_set.encode("utf-8"))
    fields = [
        context(31, result_set.encode("utf-8")),
        context(30, encode_integer(start)),
        context(29, encode_integer(count)),
        context(19, simple_element_set, constructed=True),
    ]
    if record_syntax_oid is not None:
        fields.append(context(104, encode_oid(record_syntax_oid)))
    return encode_tlv(2, True, 24, b"".join(fields))


def encode_close_request() -> bytes:
    return encode_tlv(2, True, 48, context(211, encode_integer(0)))


def decode_close_response(data: bytes) -> None:
    response = _decode_apdu(data, 48, "CloseResponse")
    decode_integer(_required(response.children(), 2, 211, "close reason"))


def decode_present_response(
    data: bytes,
    *,
    expected_record_syntax_oid: str | None = None,
    start_position: int = 1,
) -> PresentResult:
    response = _decode_apdu(data, 25, "PresentResponse")
    fields = response.children()
    returned = decode_integer(_required(fields, 2, 24, "number of records returned"))
    next_position = decode_integer(_required(fields, 2, 25, "next result-set position"))
    status = decode_integer(_required(fields, 2, 27, "present status"))
    if status not in (0, 1, 2, 3, 4):
        raise _diagnostic_error(fields, f"Z39.50 present failed with status {status}")
    records_element = _find(fields, 2, 28)
    records, diagnostics = (
        _decode_records(
            records_element,
            expected_record_syntax_oid=expected_record_syntax_oid,
            start_position=start_position,
        )
        if records_element
        else ((), ())
    )
    if returned < 0 or next_position < 0:
        raise Z3950Error("Z39.50 server returned invalid PresentResponse positions")
    return PresentResult(records, returned, next_position, diagnostics)


def _encode_rpn(query: Query, *, term_encoding: str) -> bytes:
    if isinstance(query, SearchTerm):
        encoded_attributes = []
        for attribute_type, attribute_value in query.attributes:
            attribute = []
            if query.attribute_set_oid is not None:
                attribute.append(context(1, encode_oid(query.attribute_set_oid)))
            attribute.extend(
                (
                    context(120, encode_integer(attribute_type)),
                    context(121, encode_integer(attribute_value)),
                )
            )
            encoded_attributes.append(sequence(*attribute))
        attributes = b"".join(encoded_attributes)
        attribute_list = context(44, attributes, constructed=True)
        attributes_plus_term = context(
            102,
            attribute_list + context(45, query.value.encode(term_encoding)),
            constructed=True,
        )
        return context(0, attributes_plus_term, constructed=True)

    if isinstance(query, BooleanQuery):
        operator_number = {AND: 0, OR: 1, AND_NOT: 2}[query.operator]
        operator = context(46, context(operator_number, b""), constructed=True)
        return context(
            1,
            _encode_rpn(query.left, term_encoding=term_encoding)
            + _encode_rpn(query.right, term_encoding=term_encoding)
            + operator,
            constructed=True,
        )

    raise TypeError(f"Unsupported Z39.50 query node: {type(query).__name__}")


def _decode_records(
    records_element: Element,
    *,
    expected_record_syntax_oid: str | None = None,
    start_position: int = 1,
) -> tuple[tuple[bytes, ...], tuple[RecordDiagnostic, ...]]:
    records = []
    diagnostics = []
    for offset, name_plus_record in enumerate(records_element.children()):
        position = start_position + offset
        if name_plus_record.tag_class != 0 or name_plus_record.tag_number != 16:
            diagnostics.append(RecordDiagnostic(position, "invalid NamePlusRecord"))
            continue
        record_choice = _find(name_plus_record.children(), 2, 1)
        if record_choice is None or not record_choice.constructed:
            diagnostics.append(RecordDiagnostic(position, "record choice is missing or malformed"))
            continue
        alternatives = record_choice.children()
        if len(alternatives) != 1:
            diagnostics.append(RecordDiagnostic(position, "ambiguous record choice"))
            continue
        selected = alternatives[0]
        if selected.tag_class == 2 and selected.tag_number == 2 and selected.constructed:
            diagnostics.append(_decode_surrogate_diagnostic(selected, position))
            continue
        if selected.tag_class != 2 or selected.tag_number != 1 or not selected.constructed:
            diagnostics.append(RecordDiagnostic(position, "unsupported record encoding"))
            continue

        external_elements = selected.children()
        if (
            len(external_elements) != 1
            or external_elements[0].tag_class != 0
            or external_elements[0].tag_number != 8
            or not external_elements[0].constructed
        ):
            diagnostics.append(RecordDiagnostic(position, "record has no valid EXTERNAL value"))
            continue
        external_parts = external_elements[0].children()
        if not external_parts or (
            external_parts[0].tag_class,
            external_parts[0].tag_number,
            external_parts[0].constructed,
        ) != (0, 6, False):
            diagnostics.append(RecordDiagnostic(position, "record has no syntax OID"))
            continue
        if expected_record_syntax_oid is not None and external_parts[0].value != encode_oid(
            expected_record_syntax_oid
        ):
            diagnostics.append(
                RecordDiagnostic(position, "record syntax differs from requested OID")
            )
            continue
        octet_aligned = _find(external_parts, 2, 1)
        if octet_aligned is None or octet_aligned.constructed:
            diagnostics.append(RecordDiagnostic(position, "record is not octet-aligned"))
            continue
        records.append(octet_aligned.value)
    return tuple(records), tuple(diagnostics)


def _decode_surrogate_diagnostic(element: Element, position: int) -> RecordDiagnostic:
    try:
        details = element.children()
        condition_element = next(
            (item for item in details if item.tag_class == 0 and item.tag_number == 2), None
        )
        condition = decode_integer(condition_element) if condition_element is not None else None
        addinfo_element = next(
            (
                item
                for item in details
                if item is not condition_element and item.tag_class == 0 and item.tag_number != 6
            ),
            None,
        )
        addinfo = (
            addinfo_element.value.decode("utf-8", errors="replace")
            if addinfo_element is not None
            else None
        )
        return RecordDiagnostic(position, "surrogate diagnostic", condition, addinfo)
    except (BERError, ValueError):
        return RecordDiagnostic(position, "malformed surrogate diagnostic")


def _decode_apdu(data: bytes, expected_tag: int, description: str) -> Element:
    try:
        element = parse_element(data)
    except BERError as exc:
        raise Z3950Error(f"Malformed Z39.50 {description}") from exc
    if element.tag_class != 2 or element.tag_number != expected_tag or not element.constructed:
        raise Z3950Error(f"Expected Z39.50 {description}", retryable=True)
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
        info = _diagnostic_addinfo(details[2]) if len(details) > 2 else ""
    except (BERError, IndexError, ValueError):
        return Z3950Error(fallback)
    suffix = f" ({code})"
    if info:
        suffix += f": {info}"
    return Z3950Error(fallback + suffix)


def _diagnostic_addinfo(element: Element) -> str:
    """Decode v3Addinfo whether it is primitive or explicitly constructed."""
    if element.constructed:
        for child in element.children():
            text = _diagnostic_addinfo(child)
            if text:
                return text
        return ""
    return element.value.decode("utf-8", errors="replace")
