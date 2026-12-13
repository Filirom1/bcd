"""Persistent asyncio transport for the supported Z39.50 APDUs."""

import asyncio
import codecs
import logging

from .apdu import (
    BIB1_OID,
    DEFAULT_RESULT_SET,
    decode_close_response,
    decode_initialize_response,
    decode_present_response,
    decode_search_response,
    encode_close_request,
    encode_initialize_request,
    encode_present_request,
    encode_search_request,
)
from .ber import BERError
from .errors import Z3950Error
from .query import Query

logger = logging.getLogger(__name__)

_DEFAULT_MAX_MESSAGE_SIZE = 16 * 1024 * 1024


class AsyncZ3950Connection:
    """One serialized Z39.50 association, opened lazily and reused until close."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        database: str,
        authentication: str | None = None,
        user_id: str | None = None,
        group_id: str | None = None,
        password: str | None = None,
        timeout: float = 20.0,
        max_message_size: int = _DEFAULT_MAX_MESSAGE_SIZE,
        record_syntax_oid: str | None = None,
        attribute_set_oid: str = BIB1_OID,
        query_encoding: str = "utf-8",
        element_set: str = "F",
        preferred_message_size: int | None = None,
        maximum_record_size: int | None = None,
    ) -> None:
        if not host or not 1 <= port <= 65535 or not database:
            raise ValueError("Invalid Z39.50 endpoint")
        if authentication is not None and (
            not authentication or any(not " " <= char <= "~" for char in authentication)
        ):
            raise ValueError("Open authentication must be a non-empty VisibleString")
        if authentication is not None and any(
            value is not None for value in (user_id, group_id, password)
        ):
            raise ValueError("Open authentication and idPass authentication are mutually exclusive")
        if any(
            value is not None and (not isinstance(value, str) or not value)
            for value in (user_id, group_id, password)
        ):
            raise ValueError("idPass credentials, when provided, must be non-empty strings")
        if not element_set:
            raise ValueError("element_set must not be empty")
        if timeout <= 0 or max_message_size < 1:
            raise ValueError("Invalid Z39.50 connection limits")
        preferred_message_size = (
            max_message_size if preferred_message_size is None else preferred_message_size
        )
        maximum_record_size = (
            max_message_size if maximum_record_size is None else maximum_record_size
        )
        if (
            isinstance(max_message_size, bool)
            or not isinstance(max_message_size, int)
            or not 1 <= max_message_size <= 2**31 - 1
            or isinstance(preferred_message_size, bool)
            or not isinstance(preferred_message_size, int)
            or not 1 <= preferred_message_size <= max_message_size
            or isinstance(maximum_record_size, bool)
            or not isinstance(maximum_record_size, int)
            or not 1 <= maximum_record_size <= max_message_size
        ):
            raise ValueError("Initialize sizes must be positive and fit the connection limit")
        codecs.lookup(query_encoding)
        self.host = host
        self.port = port
        self.database = database
        self.authentication = authentication
        self.user_id = user_id
        self.group_id = group_id
        self.password = password
        self.timeout = timeout
        self.max_message_size = max_message_size
        self.record_syntax_oid = record_syntax_oid
        self.attribute_set_oid = attribute_set_oid
        self.query_encoding = query_encoding
        self.element_set = element_set
        self.preferred_message_size = preferred_message_size
        self.maximum_record_size = maximum_record_size
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def close(self) -> None:
        async with self._lock:
            await self._close_association()

    async def _close_association(self) -> None:
        reader = self._reader
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            try:
                if writer.is_closing() or reader is None:
                    return
                writer.write(encode_close_request())
                await asyncio.wait_for(writer.drain(), timeout=self.timeout)
                response = await asyncio.wait_for(
                    _read_message(reader, self.max_message_size),
                    timeout=self.timeout,
                )
                decode_close_response(response)
            except (
                asyncio.TimeoutError,
                OSError,
                asyncio.IncompleteReadError,
                BERError,
                Z3950Error,
            ) as exc:
                logger.debug("Z39.50 Close handshake failed; closing socket anyway: %s", exc)
            finally:
                await self._discard_writer(writer)

    async def search(
        self,
        query: Query,
        *,
        limit: int | None,
        page_size: int,
        max_pages: int,
        timeout: float | None = None,
        element_set: str | None = None,
    ) -> list[bytes]:
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")
        if page_size < 1 or max_pages < 1:
            raise ValueError("page_size and max_pages must be positive")
        effective_timeout = self.timeout if timeout is None else timeout
        if effective_timeout <= 0:
            raise ValueError("timeout must be positive")

        association_in_use = False
        try:
            async with asyncio.timeout(effective_timeout):
                async with self._lock:
                    association_in_use = True
                    await self._ensure_initialized(effective_timeout)
                    search = encode_search_request(
                        query,
                        self.database,
                        attribute_set_oid=self.attribute_set_oid,
                        query_encoding=self.query_encoding,
                    )
                    search_response = await self._exchange(search, effective_timeout)
                    result = decode_search_response(search_response)
                    if result.hit_count == 0:
                        return []

                    effective_page_size = min(page_size, limit) if limit is not None else page_size
                    max_raw_count = min(result.hit_count, effective_page_size * max_pages)
                    records = []
                    position = 1
                    pages = 0
                    while position <= max_raw_count:
                        count = min(effective_page_size, max_raw_count - position + 1)
                        present = encode_present_request(
                            DEFAULT_RESULT_SET,
                            position,
                            count,
                            record_syntax_oid=self.record_syntax_oid,
                            element_set=self.element_set if element_set is None else element_set,
                        )
                        response = decode_present_response(
                            await self._exchange(present, effective_timeout),
                            expected_record_syntax_oid=self.record_syntax_oid,
                            start_position=position,
                        )
                        pages += 1
                        for diagnostic in response.diagnostics:
                            logger.warning(
                                "Z39.50 skipped record %d: %s",
                                diagnostic.position,
                                diagnostic.message,
                            )
                        if response.returned_count == 0 and (
                            response.next_position == 0 or response.next_position <= position
                        ):
                            raise Z3950Error(
                                f"Z39.50 Present stalled at record {position} "
                                f"of {result.hit_count}"
                            )
                        records.extend(response.records)
                        if limit is not None and len(records) >= limit:
                            return records[:limit]
                        if response.next_position == 0:
                            break
                        if response.next_position <= position:
                            raise Z3950Error(
                                f"Z39.50 Present did not advance beyond record {position}"
                            )
                        position = response.next_position
                        if pages >= max_pages and position <= max_raw_count:
                            raise Z3950Error(
                                f"Z39.50 pagination exceeded the safety limit of {max_pages} pages"
                            )

                    if result.hit_count > effective_page_size * max_pages and (
                        limit is None or len(records) < limit
                    ):
                        raise Z3950Error(
                            f"Z39.50 pagination exceeded the safety limit of {max_pages} pages"
                        )
                    return records
        except asyncio.CancelledError:
            if association_in_use:
                self._abort_connection()
            raise
        except (asyncio.TimeoutError, OSError, asyncio.IncompleteReadError, BERError) as exc:
            if association_in_use:
                await self._discard_connection()
            raise Z3950Error(
                f"Z39.50 transport failed: {exc}",
                retryable=True,
            ) from exc
        except Z3950Error:
            if association_in_use:
                await self._discard_connection()
            raise

    async def _ensure_initialized(self, timeout: float) -> None:
        if self.is_connected:
            return
        await self._close_association()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port),
                timeout=timeout,
            )
            response = await self._exchange(
                encode_initialize_request(
                    self.authentication,
                    user_id=self.user_id,
                    group_id=self.group_id,
                    password=self.password,
                    preferred_message_size=self.preferred_message_size,
                    maximum_record_size=self.maximum_record_size,
                ),
                timeout,
            )
            decode_initialize_response(response)
        except (asyncio.TimeoutError, OSError, asyncio.IncompleteReadError, BERError) as exc:
            await self._discard_connection()
            raise Z3950Error(
                f"Could not initialize Z39.50 association: {exc}",
                retryable=True,
            ) from exc
        except Z3950Error:
            await self._discard_connection()
            raise

    async def _exchange(self, request: bytes, timeout: float) -> bytes:
        if self._reader is None or self._writer is None:
            raise Z3950Error("Z39.50 association is not connected", retryable=True)
        self._writer.write(request)
        await asyncio.wait_for(self._writer.drain(), timeout=timeout)
        return await asyncio.wait_for(
            _read_message(self._reader, self.max_message_size),
            timeout=timeout,
        )

    def _abort_connection(self) -> None:
        """Synchronously discard an association whose APDU stream is out of sync."""
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            writer.close()

    async def _discard_connection(self) -> None:
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            await self._discard_writer(writer)

    @staticmethod
    async def _discard_writer(writer: asyncio.StreamWriter) -> None:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def _read_message(reader: asyncio.StreamReader, max_message_size: int) -> bytes:
    return await _read_element_bytes(reader, max_message_size, depth=0)


async def _read_element_bytes(reader: asyncio.StreamReader, max_size: int, *, depth: int) -> bytes:
    if depth > 64:
        raise BERError("BER nesting is too deep")
    header = bytearray(await reader.readexactly(1))
    constructed = bool(header[0] & 0x20)
    if header[0] & 0x1F == 0x1F:
        for _ in range(6):
            octet = (await reader.readexactly(1))[0]
            header.append(octet)
            if not octet & 0x80:
                break
        else:
            raise BERError("BER tag number is too large")

    first_length = (await reader.readexactly(1))[0]
    header.append(first_length)
    if first_length < 0x80:
        length = first_length
    else:
        length_octets = first_length & 0x7F
        if length_octets == 0:
            if not constructed:
                raise BERError("Primitive BER elements cannot use indefinite lengths")
            if len(header) > max_size:
                raise BERError("Z39.50 message exceeds the configured size limit")
            message = bytearray(header)
            while True:
                if len(message) >= max_size:
                    raise BERError("Z39.50 message exceeds the configured size limit")
                child = await _read_element_bytes(
                    reader,
                    max_size - len(message),
                    depth=depth + 1,
                )
                message.extend(child)
                if child == b"\x00\x00":
                    return bytes(message)

        if length_octets > 4:
            raise BERError("BER message length is too large")
        encoded_length = await reader.readexactly(length_octets)
        header.extend(encoded_length)
        length = int.from_bytes(encoded_length, "big")

    if len(header) + length > max_size:
        raise BERError("Z39.50 message exceeds the configured size limit")
    return bytes(header) + await reader.readexactly(length)
