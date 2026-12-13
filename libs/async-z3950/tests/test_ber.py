import pytest
from async_z3950.ber import (
    BERError,
    context,
    decode_boolean,
    decode_integer,
    encode_bit_string,
    encode_oid,
    encode_tlv,
    parse_element,
)


def test_ber_encodes_and_decodes_high_context_tag():
    encoded = context(130, b"record", constructed=True)

    decoded = parse_element(encoded)

    assert (decoded.tag_class, decoded.tag_number, decoded.constructed) == (2, 130, True)
    assert decoded.value == b"record"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, b"\x00"), (127, b"\x7f"), (128, b"\x00\x80"), (-128, b"\x80"), (-129, b"\xff\x7f")],
)
def test_ber_integer_encoding(value, expected):
    encoded = encode_tlv(0, False, 2, expected)

    assert decode_integer(parse_element(encoded)) == value


def test_oid_encoding_matches_bib1_profile_identifier():
    assert encode_oid("1.2.840.10003.3.1") == bytes.fromhex("2a 86 48 ce 13 03 01")


def test_bit_string_marks_version_and_named_result_set_bits():
    assert encode_bit_string({0, 1, 2}) == b"\x05\xe0"
    assert encode_bit_string({0, 1, 14}) == b"\x01\xc0\x02"


def test_indefinite_length_is_decoded():
    element = parse_element(b"\x30\x80\x02\x01\x01\x00\x00")

    assert decode_integer(element.children()[0]) == 1


def test_primitive_indefinite_length_is_rejected():
    with pytest.raises(BERError, match="Primitive"):
        parse_element(b"\x04\x80\x00\x00")


def test_indefinite_length_nesting_is_bounded():
    nested = b"\x30\x80" * 66 + b"\x00\x00" * 66

    with pytest.raises(BERError, match="nesting"):
        parse_element(nested)


def test_invalid_boolean_is_rejected():
    with pytest.raises(BERError, match="BOOLEAN"):
        decode_boolean(parse_element(b"\x01\x02\x00\x00"))
