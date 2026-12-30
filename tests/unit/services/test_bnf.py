"""Unit tests for BNF SRU API service."""

import pytest
from marc_records import format_personal_name, parse_page_count

from src.bcd_api.services.external.catalog.providers.bnf.marc_policy import (
    has_illustrations,
    parse_binding_type,
)
from src.bcd_api.services.external.catalog.providers.bnf.sru import parse_unimarc_xml


class TestHelperFunctions:
    """Test utility/helper functions."""

    def testparse_page_count(self):
        """Test page count extraction."""
        assert parse_page_count("83 p.") == 83
        assert parse_page_count("128 p. ; 21 cm") == 128
        assert parse_page_count("245 p.-[16] p. de pl.") == 245
        assert parse_page_count("1 vol. (352 p.)") == 352
        assert parse_page_count("Non paginé [24] p.") == 24
        assert parse_page_count("invalid") is None

    def testparse_binding_type(self):
        """Test binding type parsing."""
        assert parse_binding_type("rel.") == "hardcover"
        assert parse_binding_type("relié") == "hardcover"
        assert parse_binding_type("cart.") == "hardcover"
        assert parse_binding_type("br.") == "paperback"
        assert parse_binding_type("broché") == "paperback"
        assert parse_binding_type("unknown") is None

    def testhas_illustrations(self):
        """Test illustration detection."""
        assert has_illustrations("ill. en coul.") is True
        assert has_illustrations("couv. ill.") is True
        assert has_illustrations("Illustré par") is True
        assert has_illustrations("texte seulement") is False
        assert has_illustrations("sans images") is False

    def testformat_personal_name(self):
        """Test author name parsing."""
        assert format_personal_name("Petit", "Dominique") == "Petit, Dominique"
        assert format_personal_name("Rowling", None) == "Rowling"
        assert format_personal_name(None, "J.K.") == "J.K."
        assert format_personal_name(None, None) is None


def _with_cover_reference(xml: bytes, label: str, ark: str = "ark:/12148/cb44216916w") -> bytes:
    record_open = b'<mxc:record xmlns:mxc="info:lc/xmlns/marcxchange-v2">'
    controlfield = f'<mxc:controlfield tag="003">{ark}</mxc:controlfield>'.encode()
    cover_field = f"""<mxc:datafield tag="856" ind1=" " ind2="2">
      <mxc:subfield code="u">67285</mxc:subfield>
      <mxc:subfield code="b">{label}</mxc:subfield>
    </mxc:datafield>""".encode()
    xml = xml.replace(record_open, record_open + controlfield, 1)
    return xml.replace(b"</mxc:record>", cover_field + b"</mxc:record>", 1)


class TestParseUnimarcXML:
    """Test UNIMARC XML parsing."""

    @pytest.fixture
    def sample_unimarc_xml(self):
        """Sample UNIMARC XML response from BNF."""
        return """<?xml version="1.0" encoding="UTF-8"?>
<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">
  <srw:numberOfRecords>1</srw:numberOfRecords>
  <srw:records>
    <srw:record>
      <srw:recordData>
        <mxc:record xmlns:mxc="info:lc/xmlns/marcxchange-v2">
          <mxc:datafield tag="010" ind1=" " ind2=" ">
            <mxc:subfield code="a">2-8006-8734-7</mxc:subfield>
            <mxc:subfield code="b">rel.</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="101" ind1="0" ind2=" ">
            <mxc:subfield code="a">fre</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="102" ind1=" " ind2=" ">
            <mxc:subfield code="a">BE</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="200" ind1="1" ind2=" ">
            <mxc:subfield code="a">L'équipe des mascrottes</mxc:subfield>
            <mxc:subfield code="f">une histoire de Dominique Petit</mxc:subfield>
            <mxc:subfield code="g">ill. par Marina Rouzé</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="210" ind1=" " ind2=" ">
            <mxc:subfield code="c">Hemma</mxc:subfield>
            <mxc:subfield code="d">2004</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="215" ind1=" " ind2=" ">
            <mxc:subfield code="a">83 p.</mxc:subfield>
            <mxc:subfield code="c">ill. en coul.</mxc:subfield>
            <mxc:subfield code="d">18 cm</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="225" ind1="|" ind2=" ">
            <mxc:subfield code="a">La mini C</mxc:subfield>
            <mxc:subfield code="v">24</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="330" ind1=" " ind2=" ">
            <mxc:subfield code="a">Pour pouvoir exploiter sa dernière découverte...</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="700" ind1=" " ind2="|">
            <mxc:subfield code="a">Petit</mxc:subfield>
            <mxc:subfield code="b">Dominique</mxc:subfield>
          </mxc:datafield>
          <mxc:datafield tag="702" ind1=" " ind2="|">
            <mxc:subfield code="a">Rouzé</mxc:subfield>
            <mxc:subfield code="b">Marina</mxc:subfield>
            <mxc:subfield code="4">440</mxc:subfield>
          </mxc:datafield>
        </mxc:record>
      </srw:recordData>
    </srw:record>
  </srw:records>
</srw:searchRetrieveResponse>""".encode(
            "utf-8"
        )

    def test_parse_unimarc_success(self, sample_unimarc_xml):
        """Test successful parsing of UNIMARC XML."""
        result = parse_unimarc_xml(sample_unimarc_xml)

        assert result is not None
        assert result["isbn"] == "9782800687346"
        assert result["isbns"] == ["9782800687346"]
        assert result["title"] == "L'équipe des mascrottes"
        assert result["publisher"] == "Hemma"
        assert result["publication_year"] == 2004
        assert result["language"] == "fr"
        assert result["country_code"] == "BE"
        assert "marc_country_code" not in result
        assert result["binding_type"] == "hardcover"
        assert result["page_count"] == 83
        assert result["has_illustrations"] is True
        assert result["dimensions"] == "18 cm"
        assert result["collection"] == "La mini C"
        assert result["series_number"] == "24"
        assert result["description"] == "Pour pouvoir exploiter sa dernière découverte..."
        assert result["authors"] == ["Petit, Dominique"]
        assert result["illustrators"] == ["Rouzé, Marina"]
        assert result["medium_type"] == "Livre"
        assert result["target_audience"] == "child"
        assert "cover_url" not in result

    def test_parse_unimarc_front_cover_adds_bnf_remote_preview_url(self, sample_unimarc_xml):
        xml = _with_cover_reference(sample_unimarc_xml, "Première de couverture")

        result = parse_unimarc_xml(xml)

        assert result["ark"] == "ark:/12148/cb44216916w"
        assert result["binding_type"] == "hardcover"
        assert result["cover_url"] == (
            "https://openapi.bnf.fr/couverture/image/image/recupererImage"
            "?idArk=ark%3A%2F12148%2Fcb44216916w&couverture=1"
        )

    def test_parse_unimarc_back_cover_does_not_set_front_cover_preview(self, sample_unimarc_xml):
        xml = _with_cover_reference(sample_unimarc_xml, "Quatrième de couverture")

        result = parse_unimarc_xml(xml)

        assert "cover_url" not in result

    def test_parse_unimarc_cover_without_valid_ark_does_not_set_preview(self, sample_unimarc_xml):
        xml = _with_cover_reference(sample_unimarc_xml, "Première de couverture", "not-an-ark")

        result = parse_unimarc_xml(xml)

        assert "cover_url" not in result

    def test_parse_unimarc_no_records(self):
        """Test parsing when no records found."""
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">
  <srw:numberOfRecords>0</srw:numberOfRecords>
</srw:searchRetrieveResponse>""".encode(
            "utf-8"
        )

        result = parse_unimarc_xml(xml)
        assert result is None

    def test_parse_unimarc_invalid_xml(self):
        """Test parsing invalid XML."""
        invalid_xml = b"<invalid>xml"
        result = parse_unimarc_xml(invalid_xml)
        assert result is None
