import pytest
from async_z3950.apdu import (
    _diagnostic_error,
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
from async_z3950.query import AND, AND_NOT, BooleanQuery, SearchTerm


def _find(elements, tag_class, tag_number):
    return next(
        element
        for element in elements
        if element.tag_class == tag_class and element.tag_number == tag_number
    )


def test_initialize_request_can_omit_open_authentication():
    request = parse_element(encode_initialize_request(None))

    assert all(field.tag_number != 7 for field in request.children())


def test_initialize_request_uses_version3_auth_and_named_result_sets():
    request = parse_element(encode_initialize_request("Z3950/Z3950_BNF"))
    fields = request.children()

    assert (request.tag_class, request.tag_number, request.constructed) == (2, 20, True)
    assert _find(fields, 2, 3).value == b"\x05\xe0"
    assert _find(fields, 2, 4).value == b"\x01\xc0\x02"
    open_authentication = _find(fields, 2, 7).children()[0]
    assert (open_authentication.tag_class, open_authentication.tag_number) == (0, 26)
    assert open_authentication.value == b"Z3950/Z3950_BNF"


def test_initialize_request_encodes_idpass_and_configurable_message_sizes():
    request = parse_element(
        encode_initialize_request(
            user_id="reader",
            group_id="public",
            password="secret",
            preferred_message_size=2_000_000,
            maximum_record_size=3_000_000,
        )
    )
    fields = request.children()
    auth_choice = _find(fields, 2, 7).children()[0]
    credentials = auth_choice.children()

    assert (auth_choice.tag_class, auth_choice.tag_number, auth_choice.constructed) == (2, 1, True)
    assert [(item.tag_number, item.value) for item in credentials] == [
        (0, b"reader"),
        (1, b"public"),
        (2, b"secret"),
    ]
    assert decode_integer(_find(fields, 2, 5)) == 2_000_000
    assert decode_integer(_find(fields, 2, 6)) == 3_000_000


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


def test_search_request_uses_configured_attribute_set_oid():
    request = parse_element(
        encode_search_request(
            SearchTerm("term", ((1, 7),)),
            "catalog",
            attribute_set_oid="1.2.840.10003.3.2",
        )
    )
    query_choice = _find(request.children(), 2, 21).children()[0]

    assert query_choice.children()[0].value == encode_oid("1.2.840.10003.3.2")


def test_search_term_validates_attributes_and_nonempty_values():
    with pytest.raises(ValueError, match="must not be empty"):
        SearchTerm(" ", ())
    with pytest.raises(ValueError, match="non-negative integer pairs"):
        SearchTerm("query", ((1, -4),))
    with pytest.raises(ValueError, match="object identifier"):
        SearchTerm("query", (), attribute_set_oid="invalid")


def test_search_request_encodes_terms_with_configured_query_charset():
    request = parse_element(
        encode_search_request(
            SearchTerm("été", ((1, 4),)),
            "catalog",
            query_encoding="iso-8859-1",
        )
    )
    query_choice = _find(request.children(), 2, 21).children()[0]
    term = _find(query_choice.children()[1].children()[0].children(), 2, 45)

    assert term.value == b"\xe9t\xe9"


def test_search_request_can_leave_index_selection_to_the_server():
    request = parse_element(encode_search_request(SearchTerm("donald knuth", ()), "catalog"))
    query_choice = _find(request.children(), 2, 21).children()[0]
    attributes_plus_term = query_choice.children()[1].children()[0]
    attribute_list = _find(attributes_plus_term.children(), 2, 44)

    assert attribute_list.children() == []


def test_search_request_can_override_attribute_set_for_one_query_term():
    gils_oid = "1.2.840.10003.5.1000.81.1"
    request = parse_element(
        encode_search_request(
            SearchTerm("Washington", ((1, 2008),), attribute_set_oid=gils_oid),
            "catalog",
            attribute_set_oid="1.2.840.10003.3.1",
        )
    )
    query_choice = _find(request.children(), 2, 21).children()[0]
    attributes_plus_term = query_choice.children()[1].children()[0]
    attribute = _find(attributes_plus_term.children(), 2, 44).children()[0]

    assert _find(attribute.children(), 2, 1).value == encode_oid(gils_oid)
    assert decode_integer(_find(attribute.children(), 2, 120)) == 1
    assert decode_integer(_find(attribute.children(), 2, 121)) == 2008


def test_search_request_encodes_boolean_query_as_type1_rpn():
    query = BooleanQuery(
        AND,
        SearchTerm("feroe", ((1, 4), (4, 2))),
        SearchTerm("e", ((1, 1031),)),
    )
    request = parse_element(encode_search_request(query, "TOUT-UTF8"))
    query_choice = _find(request.children(), 2, 21).children()[0]
    rpn_boolean = query_choice.children()[1].children()

    assert query_choice.tag_number == 1
    assert rpn_boolean[-1].tag_number == 46
    assert rpn_boolean[-1].children()[0].tag_number == 0


def test_search_request_encodes_and_not_as_a_recursive_type1_boolean_operator():
    query = BooleanQuery(
        AND_NOT,
        SearchTerm("fiction", ((1, 21),)),
        SearchTerm("juvenile", ((1, 21),)),
    )
    request = parse_element(encode_search_request(query, "catalog"))
    query_choice = _find(request.children(), 2, 21).children()[0]
    rpn_boolean = query_choice.children()[1].children()

    assert rpn_boolean[-1].tag_number == 46
    assert rpn_boolean[-1].children()[0].tag_number == 2


def test_unexpected_apdu_is_marked_retryable_for_reconnection():
    close_response = encode_tlv(2, True, 48, context(211, encode_integer(0)))

    with pytest.raises(Z3950Error, match="Expected Z39.50 SearchResponse") as caught:
        decode_search_response(close_response)

    assert caught.value.retryable is True


def test_search_diagnostic_without_addinfo_keeps_the_code():
    diagnostic = parse_element(
        context(
            130,
            encode_tlv(0, False, 6, encode_oid("1.2.840.10003.4.1"))
            + context(1, encode_integer(109)),
            constructed=True,
        )
    )

    error = _diagnostic_error([diagnostic], "Z39.50 search failed")

    assert str(error) == "Z39.50 search failed (109)"


def test_search_diagnostic_decodes_constructed_addinfo():
    addinfo = context(
        2,
        encode_tlv(0, False, 26, b"credential rejected"),
        constructed=True,
    )
    diagnostic = parse_element(
        context(
            130,
            encode_tlv(0, False, 6, encode_oid("1.2.840.10003.4.1"))
            + context(1, encode_integer(109))
            + addinfo,
            constructed=True,
        )
    )

    error = _diagnostic_error([diagnostic], "Z39.50 search failed")

    assert str(error) == "Z39.50 search failed (109): credential rejected"


def test_present_request_uses_configured_record_syntax_and_element_set():
    syntax_oid = "1.2.840.10003.5.1"
    request = parse_element(encode_present_request("1", 3, 2, "B", record_syntax_oid=syntax_oid))
    fields = request.children()
    record_composition = _find(fields, 2, 19).children()[0]

    assert (request.tag_class, request.tag_number) == (2, 24)
    assert _find(fields, 2, 31).value == b"1"
    assert decode_integer(_find(fields, 2, 30)) == 3
    assert decode_integer(_find(fields, 2, 29)) == 2
    assert record_composition.value == b"B"
    assert _find(fields, 2, 104).value == encode_oid(syntax_oid)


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


def test_present_preserves_good_records_and_reports_surrogate_and_syntax_diagnostics():
    expected_oid = "1.2.840.10003.5.1"

    def record_item(record, oid):
        external = encode_tlv(
            0,
            True,
            8,
            encode_tlv(0, False, 6, encode_oid(oid)) + context(1, record),
        )
        return sequence(context(1, context(1, external, constructed=True), constructed=True))

    bad_syntax = record_item(b"wrong syntax", "1.2.840.10003.5.2")
    surrogate = context(
        2,
        encode_tlv(0, False, 6, encode_oid("1.2.840.10003.4.1"))
        + encode_tlv(0, False, 2, encode_integer(14))
        + encode_tlv(0, False, 26, b"record unavailable"),
        constructed=True,
    )
    surrogate_item = sequence(context(1, surrogate, constructed=True))
    good_record = record_item(b"valid record", expected_oid)
    records = context(28, bad_syntax + surrogate_item + good_record, constructed=True)
    response = encode_tlv(
        2,
        True,
        25,
        context(24, encode_integer(3))
        + context(25, encode_integer(10))
        + context(27, encode_integer(0))
        + records,
    )

    result = decode_present_response(
        response,
        expected_record_syntax_oid=expected_oid,
        start_position=7,
    )

    assert result.records == (b"valid record",)
    assert [(item.position, item.condition) for item in result.diagnostics] == [(7, None), (8, 14)]
    assert result.diagnostics[1].addinfo == "record unavailable"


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
    result = decode_present_response(
        present_response, expected_record_syntax_oid="1.2.840.10003.5.2"
    )
    assert result.records == (raw_record,)
    assert result.returned_count == 1
    assert result.next_position == 2
