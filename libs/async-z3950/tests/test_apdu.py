import pytest
from async_z3950.apdu import (
    decode_close_response,
    decode_initialize_response,
    decode_present_response,
    decode_search_response,
    encode_close_request,
    encode_initialize_request,
    encode_present_request,
    encode_search_request,
)
from async_z3950.ber import (
    context,
    decode_integer,
    encode_integer,
    encode_oid,
    encode_tlv,
    parse_element,
    sequence,
)
from async_z3950.errors import Z3950Error
from async_z3950.query import BooleanQuery, SearchTerm


def _find(elements, tag_class, tag_number):
    return next(
        element
        for element in elements
        if element.tag_class == tag_class and element.tag_number == tag_number
    )


def test_initialize_request_uses_version3_auth_and_named_result_sets():
    request = parse_element(encode_initialize_request("Z3950/Z3950_BNF"))
    fields = request.children()

    assert (request.tag_class, request.tag_number, request.constructed) == (2, 20, True)
    assert _find(fields, 2, 3).value == b"\x05\xe0"
    assert _find(fields, 2, 4).value == b"\x01\xc0\x02"
    open_authentication = _find(fields, 2, 7).children()[0]
    assert (open_authentication.tag_class, open_authentication.tag_number) == (0, 26)
    assert open_authentication.value == b"Z3950/Z3950_BNF"


def test_search_request_encodes_the_bnf_title_index_and_database():
    request = parse_element(
        encode_search_request(
            SearchTerm("feroe", ((1, 4), (4, 2))),
            "TOUT-UTF8",
        )
    )
    fields = request.children()
    database = _find(fields, 2, 18).children()[0]
    result_set = _find(fields, 2, 17)
    query = _find(fields, 2, 21).children()[0]
    rpn_fields = query.children()
    attributes_plus_term = rpn_fields[1].children()[0]
    attributes = _find(attributes_plus_term.children(), 2, 44).children()
    decoded_attributes = [
        (
            decode_integer(_find(attribute.children(), 2, 120)),
            decode_integer(_find(attribute.children(), 2, 121)),
        )
        for attribute in attributes
    ]

    assert (request.tag_class, request.tag_number) == (2, 22)
    assert database.value == b"TOUT-UTF8"
    assert result_set.value == b"1"
    assert (rpn_fields[0].tag_class, rpn_fields[0].tag_number) == (0, 6)
    assert rpn_fields[0].value == encode_oid("1.2.840.10003.3.1")
    assert decoded_attributes == [(1, 4), (4, 2)]


def test_search_request_encodes_boolean_query_as_type1_rpn():
    query = BooleanQuery(
        "and",
        SearchTerm("feroe", ((1, 4), (4, 2))),
        SearchTerm("e", ((1, 1031),)),
    )
    request = parse_element(encode_search_request(query, "TOUT-UTF8"))
    query_choice = _find(request.children(), 2, 21).children()[0]
    rpn_boolean = query_choice.children()[1].children()

    assert query_choice.tag_number == 1
    assert rpn_boolean[-1].tag_number == 46
    assert rpn_boolean[-1].children()[0].tag_number == 0


def test_present_request_uses_intermarc_syntax_and_element_set_f():
    request = parse_element(encode_present_request("1", 3, 2))
    fields = request.children()
    record_composition = _find(fields, 2, 19).children()[0]

    assert (request.tag_class, request.tag_number) == (2, 24)
    assert _find(fields, 2, 31).value == b"1"
    assert decode_integer(_find(fields, 2, 30)) == 3
    assert decode_integer(_find(fields, 2, 29)) == 2
    assert record_composition.value == b"F"
    assert _find(fields, 2, 104).value == encode_oid("1.2.840.10003.5.2")


def test_close_request_uses_the_z3950_close_apdu():
    close = parse_element(encode_close_request())

    assert (close.tag_class, close.tag_number) == (2, 48)
    assert decode_integer(_find(close.children(), 2, 211)) == 0


def test_close_response_requires_a_close_reason():
    response = encode_tlv(2, True, 48, context(211, encode_integer(0)))

    assert decode_close_response(response) is None


def test_initialize_response_rejection_is_reported():
    response = encode_tlv(2, True, 21, context(12, b"\x00"))

    try:
        decode_initialize_response(response)
    except Z3950Error as exc:
        assert "rejected initialization" in str(exc)
    else:
        raise AssertionError("Rejected initialization was accepted")


def test_present_response_accepts_partial_statuses_and_rejects_failure():
    for status in range(5):
        response = encode_tlv(
            2,
            True,
            25,
            context(24, encode_integer(0))
            + context(25, encode_integer(0))
            + context(27, encode_integer(status)),
        )
        assert decode_present_response(response).returned_count == 0

    failed_response = encode_tlv(
        2,
        True,
        25,
        context(24, encode_integer(0))
        + context(25, encode_integer(0))
        + context(27, encode_integer(5)),
    )
    with pytest.raises(Z3950Error, match="present failed"):
        decode_present_response(failed_response)


def test_search_and_present_response_extract_intermarc_records():
    raw_record = b"mock ISO 2709"
    external = encode_tlv(
        0,
        True,
        8,
        encode_tlv(0, False, 6, encode_oid("1.2.840.10003.5.2")) + context(1, raw_record),
    )
    record_choice = context(
        1,
        context(1, external, constructed=True),
        constructed=True,
    )
    records = context(28, sequence(record_choice), constructed=True)
    search_response = encode_tlv(
        2,
        True,
        23,
        context(23, encode_integer(1))
        + context(24, encode_integer(0))
        + context(25, encode_integer(1))
        + context(22, b"\xff"),
    )
    present_response = encode_tlv(
        2,
        True,
        25,
        context(24, encode_integer(1))
        + context(25, encode_integer(2))
        + context(27, encode_integer(0))
        + records,
    )

    assert decode_search_response(search_response).hit_count == 1
    result = decode_present_response(present_response)
    assert result.records == (raw_record,)
    assert result.returned_count == 1
    assert result.next_position == 2
