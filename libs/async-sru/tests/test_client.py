"""Protocol behavior tests for the asynchronous SRU client."""

import httpx
import pytest
from async_sru import (
    AsyncSRUClient,
    SRUProfile,
    SRURecordProfile,
    SRUTargetConfig,
    SUDOC_PICA_RECORD_PROFILE,
)
from async_sru.errors import SRUDiagnosticError
from async_sru.client import _parse_search_response, _parse_xml

SRW = "http://www.loc.gov/zing/srw/"


def _profile(parser=None):
    return SRUProfile(
        name="test",
        record=SRURecordProfile(
            name="test-record",
            record_schema="test-record",
            parser=parser,
        ),
    )


def test_sru_target_uses_get_by_default():
    assert SRUTargetConfig(endpoint="https://catalog.example/sru").method == "GET"


def test_sudoc_profile_describes_only_the_pica_record_schema():
    assert SUDOC_PICA_RECORD_PROFILE.name == "pica"
    assert SUDOC_PICA_RECORD_PROFILE.record_schema == "pica"
    assert SUDOC_PICA_RECORD_PROFILE.parser is None


@pytest.mark.asyncio
async def test_explicit_page_limit_stops_after_an_unparseable_record():
    body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW}">
      <srw:numberOfRecords>2</srw:numberOfRecords><srw:records>
      <srw:record><srw:recordSchema>test-record</srw:recordSchema>
      <srw:recordPosition>1</srw:recordPosition><srw:recordData><record/></srw:recordData>
      </srw:record></srw:records><srw:nextRecordPosition>2</srw:nextRecordPosition>
    </srw:searchRetrieveResponse>""".encode()

    async def handler(request):
        return httpx.Response(200, content=body, request=request)

    async with AsyncSRUClient(
        target=SRUTargetConfig("https://catalog.example/sru", rate_limit=0),
        profile=_profile(lambda _record: None),
        transport=httpx.MockTransport(handler),
        page_size=1,
    ) as client:
        assert await client.search_by_query("title = test", limit=1, max_pages=1) == []


@pytest.mark.asyncio
async def test_retry_after_is_capped_by_retry_max_delay():
    attempts = 0
    delays = []

    async def sleep(delay):
        delays.append(delay)
    empty_response = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW}">
      <srw:numberOfRecords>0</srw:numberOfRecords>
    </srw:searchRetrieveResponse>""".encode()

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                503,
                headers={"Retry-After": "3600"},
                request=request,
            )
        return httpx.Response(200, content=empty_response, request=request)

    async with AsyncSRUClient(
        target=SRUTargetConfig("https://catalog.example/sru", rate_limit=0),
        profile=_profile(),
        transport=httpx.MockTransport(handler),
        max_attempts=2,
        retry_base_delay=0.1,
        retry_max_delay=1,
        sleep=sleep,
    ) as client:
        assert await client.search_raw_by_query("title = test") == []

    assert attempts == 2
    assert len(delays) == 1
    assert delays[0] == 1


def test_string_packed_record_is_unpacked_before_parser_call():
    observed = []

    def parse_record(element):
        observed.append(element.tag)
        return element.tag

    packed_record = '<marc:record xmlns:marc="urn:marc"><marc:leader>abc</marc:leader></marc:record>'
    body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW}">
      <srw:numberOfRecords>1</srw:numberOfRecords><srw:records><srw:record>
      <srw:recordSchema>test-record</srw:recordSchema><srw:recordPacking>string</srw:recordPacking>
      <srw:recordData>{packed_record.replace('<', '&lt;').replace('>', '&gt;')}</srw:recordData>
      </srw:record></srw:records></srw:searchRetrieveResponse>""".encode()

    response = _parse_search_response(body, record_parser=parse_record)

    assert observed == ["{urn:marc}record"]
    assert response.records[0].parsed_data == "{urn:marc}record"


def test_sru_diagnostic_response_is_reported_as_a_diagnostic():
    body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW}">
      <srw:diagnostics><srw:diagnostic>
      <srw:uri>info:srw/diagnostic/1/1</srw:uri><srw:message>unsupported query</srw:message>
      </srw:diagnostic></srw:diagnostics></srw:searchRetrieveResponse>""".encode()

    with pytest.raises(SRUDiagnosticError, match="unsupported query"):
        _parse_xml(body, "searchRetrieve")
