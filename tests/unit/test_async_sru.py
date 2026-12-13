"""Tests for the reusable asynchronous SRU client."""

from urllib.parse import parse_qs

import httpx
import pytest
from async_sru import (
    BNF_INTERMARCXCHANGE_RECORD_PROFILE,
    BNF_UNIMARCXCHANGE_RECORD_PROFILE,
    AsyncSRUClient,
    SRUProfile,
    SRUQueryProfile,
    SRURecordProfile,
    SRUTargetConfig,
)

SRW_NS = "http://www.loc.gov/zing/srw/"
EXPLAIN_NS = "http://explain.z3950.org/dtd/2.0/"


def test_build_cql_or_query_uses_profile_indexes_and_deduplicates_values():
    profile = SRUProfile(
        name="test",
        record=SRURecordProfile(name="test-record", record_schema="test-record"),
        query=SRUQueryProfile(indexes={"isbn": "isb"}),
    )
    client = AsyncSRUClient(
        target=SRUTargetConfig("https://catalog.example/sru"),
        profile=profile,
    )

    assert client.build_cql_or_query("isbn", ["9782070612758", "2070612759"]) == (
        '(isb = "9782070612758" or isb = "2070612759")'
    )
    assert client.build_cql_or_query("isbn", ["9782070612758", "9782070612758"]) == (
        'isb = "9782070612758"'
    )
    with pytest.raises(ValueError, match="At least one CQL value"):
        client.build_cql_or_query("isbn", [])


def _request_params(request):
    if request.method == "POST":
        return parse_qs(request.content.decode())
    return {key: [value] for key, value in request.url.params.items()}


@pytest.mark.asyncio
async def test_explain_maps_marc_syntaxes_from_gateway_retrievalinfo():
    calls = []
    body = f"""<srw:explainResponse xmlns:srw="{SRW_NS}">
      <srw:version>1.1</srw:version>
      <srw:record><srw:recordData>
        <ex:explain xmlns:ex="{EXPLAIN_NS}">
          <ex:retrievalinfo>
            <ex:retrieval syntax="usmarc" name="marc21" />
            <ex:retrieval syntax="unimarc" name="unimarc" />
            <ex:retrieval syntax="xml" name="marcxml"
              identifier="info:srw/schema/1/marcxml-v1.1" />
          </ex:retrievalinfo>
        </ex:explain>
      </srw:recordData></srw:record>
    </srw:explainResponse>""".encode()

    async def handler(request):
        params = _request_params(request)
        calls.append(params)
        return httpx.Response(200, content=body, request=request)

    profile = SRUProfile(
        name="local-z3950-gateway",
        record=SRURecordProfile(name="marcxml", record_schema="marcxml"),
    )
    target = SRUTargetConfig(
        endpoint="http://localhost:9998/",
        version="1.1",
        rate_limit=0,
    )

    async with AsyncSRUClient(
        target=target,
        profile=profile,
        rate_limit=0,
        transport=httpx.MockTransport(handler),
    ) as client:
        explain = await client.explain()
        assert explain is not None
        assert explain.version == "1.1"
        assert explain.indexes == ()
        assert [(schema.name, schema.identifier) for schema in explain.schemas] == [
            ("marc21", "usmarc"),
            ("unimarc", "unimarc"),
            ("marcxml", "info:srw/schema/1/marcxml-v1.1"),
        ]
        assert await client.explain() is explain

    assert len(calls) == 1
    assert calls[0]["operation"] == ["explain"]


@pytest.mark.asyncio
async def test_sru20_loc_explain_and_subject_search():
    index_specs = [
        ("cql", "anywhere", "Any Indexed Field", "1016"),
        ("dc", "subject", "Subject", "21"),
        ("dc", "title", "Title", "4"),
        ("bath", "name", "Name", "1002"),
        ("local", "subjectPersonalName", "Subject Personal Name", "1009"),
        ("local", "subjectCorporateName", "Subject Corporate Name", "1074"),
        ("local", "subjectConferenceName", "Subject Conference Name", "1073"),
        ("local", "subjectGeographicName", "Subject Geographic Name", "1076"),
        ("local", "subjectGenre", "Subject Genre", "1075"),
        ("local", "subjectTopical", "Subject Topical", "1079"),
        ("local", "subjectSubdivision", "Subject Subdivision", "47"),
        ("local", "subjectSubdivisionForm", "Subject Subdivision Form", "5075"),
        (
            "local",
            "subjectSubdivisionGeographical",
            "Subject Subdivision Geographical",
            "5076",
        ),
        (
            "local",
            "subjectSubdivisionChronological",
            "Subject Subdivision Chronological",
            "5077",
        ),
        (
            "local",
            "subjectSubdivisionGeneral",
            "Subject Subdivision General",
            "5079",
        ),
    ]
    explain_indexes = "".join(
        f"""<ex:index><ex:title>{title}</ex:title>
          <ex:map><ex:name set="{set_name}">{index_name}</ex:name></ex:map>
          <ex:configInfo><ex:supports type="relation">=</ex:supports></ex:configInfo>
        </ex:index>"""
        for set_name, index_name, title, _ in index_specs
    )
    explain_sets = "".join(
        f'<ex:set name="{set_name}" identifier="http://example.test/{set_name}" />'
        for set_name in ("cql", "dc", "bath", "local")
    )
    explain_schemas = """<ex:schema name="marcxml"
          identifier="info:srw/schema/1/marcxml-v1.1" sort="false">
          <ex:title>MARC21 XML</ex:title>
        </ex:schema>
        <ex:schema name="mads" identifier="info:srw/schema/1/mads-v1.0" sort="false">
          <ex:title>MADS</ex:title>
        </ex:schema>"""
    explain_body = f"""<zs:explainResponse xmlns:zs="{SRW_NS}">
      <zs:version>2.0</zs:version>
      <zs:record><zs:recordData>
        <ex:explain xmlns:ex="{EXPLAIN_NS}">
          <ex:serverInfo protocol="SRU" version="2.0">
            <ex:host>lx2.loc.gov</ex:host><ex:port>210</ex:port><ex:database>SAF</ex:database>
          </ex:serverInfo>
          <ex:databaseInfo><ex:title>Library of Congress Subject Headings</ex:title></ex:databaseInfo>
          <ex:setInfo>{explain_sets}</ex:setInfo>
          <ex:indexInfo>{explain_indexes}</ex:indexInfo>
          <ex:schemaInfo>{explain_schemas}</ex:schemaInfo>
        </ex:explain>
      </zs:recordData></zs:record>
    </zs:explainResponse>""".encode()
    search_body = f"""<zs:searchRetrieveResponse xmlns:zs="{SRW_NS}"
        xmlns:marc="http://www.loc.gov/MARC21/slim">
      <zs:version>2.0</zs:version><zs:numberOfRecords>1</zs:numberOfRecords>
      <zs:records><zs:record><zs:recordSchema>marcxml</zs:recordSchema>
        <zs:recordData><marc:record><marc:datafield tag="150">
          <marc:subfield code="a">France</marc:subfield>
        </marc:datafield></marc:record></zs:recordData>
        <zs:recordPosition>1</zs:recordPosition>
      </zs:record></zs:records>
    </zs:searchRetrieveResponse>""".encode()
    requests = []

    async def handler(request):
        params = _request_params(request)
        requests.append(params)
        content = explain_body if params["operation"] == ["explain"] else search_body
        return httpx.Response(200, content=content, request=request)

    profile = SRUProfile(
        name="loc-saf",
        record=SRURecordProfile(name="marcxml", record_schema="marcxml"),
        query=SRUQueryProfile(indexes={"subject": "dc.subject"}),
    )
    target = SRUTargetConfig(
        endpoint="http://lx2.loc.gov:210/SAF",
        version="2.0",
        rate_limit=0,
    )

    async with AsyncSRUClient(
        target=target,
        profile=profile,
        rate_limit=0,
        transport=httpx.MockTransport(handler),
        page_size=5,
    ) as client:
        explain = await client.explain()
        assert explain is not None
        assert explain.version == "2.0"
        assert len(explain.indexes) == len(index_specs)
        assert explain.supports_index("dc.subject")
        assert explain.supports_index("dc.subject")
        assert not explain.supports_index("subject")
        assert explain.indexes[1].set_identifier == "http://example.test/dc"
        assert [(schema.name, schema.identifier) for schema in explain.schemas] == [
            ("marcxml", "info:srw/schema/1/marcxml-v1.1"),
            ("mads", "info:srw/schema/1/mads-v1.0"),
        ]

        query = client.build_cql_query("subject", "France")
        response = await client.search_retrieve(query, maximum_records=5)

    assert [request["version"] for request in requests] == [["2.0"], ["2.0"]]
    assert requests[1]["query"] == ['dc.subject = "France"']
    assert requests[1]["recordSchema"] == ["marcxml"]
    assert requests[1]["maximumRecords"] == ["5"]
    assert response.number_of_records == 1
    assert response.records[0].record_schema == "marcxml"
    assert b">France<" in response.records[0].raw_xml


@pytest.mark.asyncio
async def test_explain_maps_indexset_attribute_to_qualified_index_name():
    body = f"""<zs:explainResponse xmlns:zs="{SRW_NS}">
      <zs:version>1.2</zs:version>
      <zs:record><zs:recordData>
        <ex:explain xmlns:ex="{EXPLAIN_NS}">
          <ex:indexInfo>
            <ex:indexSet name="dc" identifier="info:srw/cql-context-set/1/dc-v1.1" />
            <ex:index><ex:title>dc.title</ex:title>
              <ex:map><ex:name indexSet="dc">title</ex:name></ex:map>
            </ex:index>
          </ex:indexInfo>
          <ex:schemaInfo>
            <ex:schema name="dc" identifier="info:srw/schema/1/dc-v1.1" />
          </ex:schemaInfo>
        </ex:explain>
      </zs:recordData></zs:record>
    </zs:explainResponse>""".encode()

    async def handler(request):
        return httpx.Response(200, content=body, request=request)

    profile = SRUProfile(
        name="kb-dc",
        record=SRURecordProfile(name="dc", record_schema="dc"),
    )
    target = SRUTargetConfig(endpoint="https://jsru.kb.nl/sru/sru", rate_limit=0)
    async with AsyncSRUClient(
        target=target,
        profile=profile,
        rate_limit=0,
        transport=httpx.MockTransport(handler),
    ) as client:
        explain = await client.explain()

    assert explain is not None
    assert explain.index_names == ("dc.title",)
    assert explain.supports_index("dc.title")
    assert explain.indexes[0].set_name == "dc"
    assert explain.indexes[0].set_identifier == "info:srw/cql-context-set/1/dc-v1.1"


@pytest.mark.asyncio
async def test_get_supports_string_packing_sort_and_extension_parameters():
    observed = {}
    payload = '<doc><numberOfRecords>wrong-envelope-value</numberOfRecords><title>Wrapped</title></doc>'
    escaped = payload.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = f'''<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
      <srw:version>1.2</srw:version><srw:numberOfRecords>1</srw:numberOfRecords>
      <srw:records><srw:record><srw:recordSchema>doc</srw:recordSchema>
        <srw:recordPacking>string</srw:recordPacking><srw:recordData>{escaped}</srw:recordData>
      </srw:record></srw:records>
    </srw:searchRetrieveResponse>'''.encode()

    async def handler(request):
        observed.update(dict(request.url.params))
        observed["method"] = request.method
        return httpx.Response(200, content=body, request=request)

    profile = SRUProfile(
        name="get-docs",
        record=SRURecordProfile(
            name="doc", record_schema="doc", parser=lambda node: node.findtext("title")
        ),
    )
    async with AsyncSRUClient(
        target=SRUTargetConfig("https://example.test/sru", method="get", rate_limit=0),
        profile=profile,
        transport=httpx.MockTransport(handler),
    ) as client:
        records = await client.search_by_query(
            "title = \"A\"",
            limit=1,
            sort_keys="title,,1",
            record_packing="string",
            extra_request_data={"x-tenant": "demo"},
        )

    assert records == ["Wrapped"]
    assert observed["method"] == "GET"
    assert observed["recordPacking"] == "string"
    assert observed["sortKeys"] == "title,,1"
    assert observed["x-tenant"] == "demo"
    assert observed["maximumRecords"] == "1"


@pytest.mark.asyncio
async def test_search_skips_record_diagnostics_and_paginates_to_valid_limit(caplog):
    positions = []
    diagnostic_schema = "info:srw/schema/1/diagnostics-v1.1"

    async def handler(request):
        params = _request_params(request)
        start = int(params["startRecord"][0])
        positions.append(start)
        if start == 1:
            record = f'''<srw:record><srw:recordSchema>{diagnostic_schema}</srw:recordSchema>
              <srw:recordData><diag:diagnostics xmlns:diag="http://www.loc.gov/zing/srw/">
                <diag:diagnostic><diag:uri>info:srw/diagnostic/1/65</diag:uri>
                  <diag:message>bad record</diag:message></diag:diagnostic>
              </diag:diagnostics></srw:recordData></srw:record>'''
        elif start == 2:
            record = '''<srw:record><srw:recordSchema>doc</srw:recordSchema>
              <srw:recordData><doc /></srw:recordData></srw:record>'''
        else:
            record = '''<srw:record><srw:recordSchema>doc</srw:recordSchema>
              <srw:recordData><doc><title>Good</title></doc></srw:recordData></srw:record>'''
        body = f'''<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
          <srw:version>1.2</srw:version><srw:numberOfRecords>3</srw:numberOfRecords>
          <srw:records>{record}</srw:records><srw:nextRecordPosition>{start + 1}</srw:nextRecordPosition>
        </srw:searchRetrieveResponse>'''.encode()
        return httpx.Response(200, content=body, request=request)

    def parser(node):
        if node.findtext("./doc/title") is None:
            raise KeyError("title")
        return {"title": node.findtext("./doc/title")}

    profile = SRUProfile(
        name="paged-docs", record=SRURecordProfile("doc", "doc", parser=parser)
    )
    async with AsyncSRUClient(
        target=SRUTargetConfig("https://example.test/sru", rate_limit=0),
        profile=profile,
        page_size=1,
        transport=httpx.MockTransport(handler),
    ) as client:
        records = await client.search_by_query("title = \"Good\"", limit=1)

    assert positions == [1, 2, 3]
    assert records == [{"title": "Good"}]
    assert "bad record" not in caplog.text


def test_sru_target_rejects_invalid_methods_and_extension_parameter_names():
    with pytest.raises(ValueError, match="GET or POST"):
        SRUTargetConfig("https://example.test/sru", method="PUT")


def test_profile_relation_supports_safe_cql_modifiers_and_bnf_schemas_are_explicit():
    profile = SRUProfile(
        name="modified-cql",
        record=SRURecordProfile("marcxml", "marcxml"),
        query=SRUQueryProfile(
            indexes={"title": "dc.title"},
            relations={"title": "=/relevant"},
        ),
    )
    client = AsyncSRUClient(
        target=SRUTargetConfig("https://example.test/sru"), profile=profile
    )

    assert client.build_cql_query("title", "wizardry") == 'dc.title =/relevant "wizardry"'
    assert BNF_UNIMARCXCHANGE_RECORD_PROFILE.record_schema == "unimarcxchange"
    assert BNF_INTERMARCXCHANGE_RECORD_PROFILE.record_schema == "intermarcxchange"
    with pytest.raises(ValueError, match="Unsupported CQL relation"):
        client.build_cql_query("title", "wizardry", relation='=/relevant "injection')
