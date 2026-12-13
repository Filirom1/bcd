"""Namespace-agnostic MARCXML and MarcXchange readers and writer."""

from xml.etree import ElementTree as ET

from .marc import ISO2709Record, MARCField, MARCRecordError, MARCSubfields

_SRW_NS = "http://www.loc.gov/zing/srw/"
_MXC_NS = "info:lc/xmlns/marcxchange-v2"


def _local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _is_marc_record(element: ET.Element) -> bool:
    if _local_name(element) != "record":
        return False
    children = tuple(element)
    return not children or any(
        _local_name(child) in {"leader", "controlfield", "datafield"} for child in children
    )


def parse_marcxml_record(xml_content: object) -> ISO2709Record | None:
    """Read one MARCXML/MarcXchange record, optionally inside an SRU response.

    The returned record preserves leader text, field order, indicators and
    repeated subfields. SRU responses with ``numberOfRecords`` equal to zero,
    or without a MARC record, return ``None``. ElementTree-compatible nodes
    from other XML libraries are accepted without adding a runtime dependency.
    """
    if isinstance(xml_content, (bytes, bytearray, str)):
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError as exc:
            raise MARCRecordError("Malformed MARCXML") from exc
    elif hasattr(xml_content, "tag") and callable(getattr(xml_content, "iter", None)):
        root = xml_content
    else:
        raise TypeError("xml_content must be XML bytes, text, or an Element")

    for element in root.iter():
        if _local_name(element) != "numberOfRecords":
            continue
        try:
            if int((element.text or "").strip()) == 0:
                return None
        except ValueError as exc:
            if element.tag == f"{{{_SRW_NS}}}numberOfRecords":
                raise MARCRecordError("Invalid SRU numberOfRecords value") from exc

    marc_record = next((element for element in root.iter() if _is_marc_record(element)), None)
    if marc_record is None:
        return None

    leader = ""
    fields = []
    for element in marc_record:
        name = _local_name(element)
        if name == "leader":
            leader = element.text or ""
        elif name == "controlfield":
            fields.append(
                MARCField(
                    tag=element.get("tag", ""),
                    indicators="",
                    subfields=MARCSubfields((("_", element.text or ""),)),
                )
            )
        elif name == "datafield":
            subfields = tuple(
                (subfield.get("code", ""), subfield.text or "")
                for subfield in element
                if _local_name(subfield) == "subfield" and subfield.get("code")
            )
            fields.append(
                MARCField(
                    tag=element.get("tag", ""),
                    indicators=element.get("ind1", " ") + element.get("ind2", " "),
                    subfields=MARCSubfields(subfields),
                )
            )
    return ISO2709Record(leader=leader, fields=tuple(fields))
