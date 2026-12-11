import asyncio

import pytest
from async_z3950.ber import (
    context,
    decode_integer,
    encode_integer,
    encode_tlv,
    parse_element,
    sequence,
)
from async_z3950.connection import AsyncZ3950Connection, _read_message
from async_z3950.query import SearchTerm


def _initialize_response():
    return encode_tlv(
        2,
        True,
        21,
        context(3, b"\x05\xe0")
        + context(4, b"\x01\xc0\x02")
        + context(5, encode_integer(1_048_576))
        + context(6, encode_integer(1_048_576))
        + context(12, b"\xff"),
    )


def _search_response(hit_count=1):
    return encode_tlv(
        2,
        True,
        23,
        context(23, encode_integer(hit_count))
        + context(24, encode_integer(0))
        + context(25, encode_integer(1))
        + context(22, b"\xff"),
    )


def _present_response(records, *, returned_count=None, next_position=None):
    if isinstance(records, bytes):
        records = [records]
    name_plus_records = []
    for record in records:
        external = encode_tlv(
            0,
            True,
            8,
            bytes.fromhex("06 07 2a 86 48 ce 13 05 02") + context(1, record),
        )
        retrieval_record = context(1, external, constructed=True)
        name_plus_records.append(sequence(context(1, retrieval_record, constructed=True)))
    records_element = context(28, b"".join(name_plus_records), constructed=True)
    return encode_tlv(
        2,
        True,
        25,
        context(24, encode_integer(len(records) if returned_count is None else returned_count))
        + context(
            25,
            encode_integer((len(records) + 1 if next_position is None else next_position)),
        )
        + context(27, encode_integer(0))
        + records_element,
    )


@pytest.mark.asyncio
async def test_association_is_reused_for_search_and_present_until_close():
    raw_record = b"sample ISO 2709"
    accepted_connections = 0
    requests = []
    result_set_names = []

    async def handle_client(reader, writer):
        nonlocal accepted_connections
        accepted_connections += 1
        try:
            while True:
                message = await _read_message(reader, 1024 * 1024)
                request = parse_element(message)
                requests.append(request.tag_number)
                if request.tag_number == 20:
                    response = _initialize_response()
                elif request.tag_number == 22:
                    result_set_names.append(
                        next(field for field in request.children() if field.tag_number == 17).value
                    )
                    response = _search_response()
                elif request.tag_number == 24:
                    result_set_names.append(
                        next(field for field in request.children() if field.tag_number == 31).value
                    )
                    response = _present_response(raw_record)
                elif request.tag_number == 48:
                    response = encode_tlv(2, True, 48, context(211, encode_integer(0)))
                    writer.write(response)
                    await writer.drain()
                    return
                else:
                    raise AssertionError(f"Unexpected request APDU {request.tag_number}")
                writer.write(response)
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    host, port = server.sockets[0].getsockname()[:2]
    client = AsyncZ3950Connection(
        host=host,
        port=port,
        database="TOUT-UTF8",
        authentication="Z3950/Z3950_BNF",
    )
    try:
        query = SearchTerm("9782070649488", ((1, 7), (2, 3), (3, 3), (4, 2)))
        first = await client.search(query, limit=1, page_size=10, max_pages=1)
        second = await client.search(query, limit=1, page_size=10, max_pages=1)
        assert client.is_connected
        await client.close()
    finally:
        server.close()
        await server.wait_closed()

    assert first == [raw_record]
    assert second == [raw_record]
    assert accepted_connections == 1
    assert requests == [20, 22, 24, 22, 24, 48]
    assert result_set_names == [b"1", b"1", b"1", b"1"]


@pytest.mark.asyncio
async def test_present_uses_server_next_position_after_a_short_page():
    raw_records = [b"record one", b"record two", b"record three"]
    present_positions = []

    async def handle_client(reader, writer):
        try:
            while True:
                message = await _read_message(reader, 1024 * 1024)
                request = parse_element(message)
                if request.tag_number == 20:
                    response = _initialize_response()
                elif request.tag_number == 22:
                    response = _search_response(hit_count=3)
                elif request.tag_number == 24:
                    start = decode_integer(
                        next(field for field in request.children() if field.tag_number == 30)
                    )
                    present_positions.append(start)
                    if start == 1:
                        response = _present_response(
                            raw_records[:1], returned_count=1, next_position=2
                        )
                    else:
                        response = _present_response(
                            raw_records[1:], returned_count=2, next_position=4
                        )
                elif request.tag_number == 48:
                    writer.write(encode_tlv(2, True, 48, context(211, encode_integer(0))))
                    await writer.drain()
                    return
                else:
                    raise AssertionError(f"Unexpected request APDU {request.tag_number}")
                writer.write(response)
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    host, port = server.sockets[0].getsockname()[:2]
    client = AsyncZ3950Connection(
        host=host,
        port=port,
        database="TOUT-UTF8",
        authentication="Z3950/Z3950_BNF",
    )
    try:
        records = await client.search(
            SearchTerm("feroe", ((1, 4), (4, 2))),
            limit=None,
            page_size=2,
            max_pages=2,
        )
        await client.close()
    finally:
        server.close()
        await server.wait_closed()

    assert records == raw_records
    assert present_positions == [1, 2]


@pytest.mark.asyncio
async def test_read_message_accepts_indefinite_constructed_ber_lengths():
    reader = asyncio.StreamReader()
    message = b"\x30\x80\x02\x01\x01\x30\x80\x04\x01x\x00\x00\x00\x00"
    reader.feed_data(message)
    reader.feed_eof()

    assert await _read_message(reader, 1024) == message
    assert parse_element(message).children()[0].tag_number == 2
