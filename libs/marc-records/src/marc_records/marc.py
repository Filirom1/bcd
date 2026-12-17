"""Lossless ISO 2709 parsing and format-neutral MARC helpers."""

import logging
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Optional

TextNormalizer = Callable[[str], str]

logger = logging.getLogger(__name__)

_RECORD_END = b"\x1d"
_FIELD_END = b"\x1e"
_SUBFIELD = b"\x1f"


class MARCRecordError(ValueError):
    """Malformed ISO 2709/MARC record independent of any provider profile."""


class MARCEncodingError(MARCRecordError):
    """Record bytes cannot be decoded using the declared/configured character set."""


@dataclass(frozen=True)
class MARCSubfields:
    """Ordered MARC subfield codes and values, including repeated codes."""

    entries: tuple[tuple[str, str], ...]

    def get(self, code: str, default=None):
        values = [value for field_code, value in self.entries if field_code == code]
        return values if values else default

    def __getitem__(self, code: str) -> list[str]:
        values = self.get(code)
        if values is None:
            raise KeyError(code)
        return values

    def __iter__(self):
        return iter(self.entries)


@dataclass(frozen=True)
class MARCField:
    tag: str
    indicators: str
    subfields: MARCSubfields


@dataclass(frozen=True)
class ISO2709Record:
    leader: str
    fields: tuple[MARCField, ...]

    def values(self, tag: str, code: str) -> tuple[str, ...]:
        """Return subfield values in record order, preserving repeated codes."""
        return tuple(
            value
            for field in self.fields
            if field.tag == tag
            for value in field.subfields.get(code, ())
        )

    def first(self, tag: str, code: str) -> Optional[str]:
        """Return the first unmodified occurrence of a subfield, or ``None``."""
        return next(iter(self.values(tag, code)), None)

    def text_values(self, tag: str, code: str) -> tuple[str, ...]:
        """Return non-empty, whitespace-normalized text subfields in record order."""
        return tuple(value.strip() for value in self.values(tag, code) if value.strip())

    def text_first(self, tag: str, code: str) -> Optional[str]:
        """Return the first non-empty text subfield after edge whitespace removal."""
        return next(iter(self.text_values(tag, code)), None)

    @property
    def control_fields(self) -> dict[str, str]:
        """Return unmodified values for ISO 2709 control fields (00X)."""
        return {
            field.tag: field.subfields["_"][0]
            for field in self.fields
            if field.tag < "010" and field.subfields.get("_")
        }


def _normalize_marc_text(value: str, text_normalizer: TextNormalizer | None = None) -> str:
    normalized = text_normalizer(value) if text_normalizer is not None else value
    return normalized.strip()


def _record_text_first(
    record: ISO2709Record,
    tag: str,
    code: str,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[str]:
    value = record.text_first(tag, code)
    if not value:
        return None
    return _normalize_marc_text(value, text_normalizer) or None


def _record_text_values(
    record: ISO2709Record,
    tag: str,
    code: str,
    text_normalizer: TextNormalizer | None = None,
) -> tuple[str, ...]:
    return tuple(
        normalized
        for value in record.values(tag, code)
        if (normalized := _normalize_marc_text(value, text_normalizer))
    )


def _field_text_first(
    field: MARCField,
    code: str,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[str]:
    for value in field.subfields.get(code, []):
        if normalized := _normalize_marc_text(value, text_normalizer):
            return normalized
    return None


def normalize_marc_text(value: str, text_normalizer: TextNormalizer | None = None) -> str:
    """Apply an optional application text normalizer and trim the result."""
    return _normalize_marc_text(value, text_normalizer)


def record_text_first(
    record: ISO2709Record,
    tag: str,
    code: str,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[str]:
    """Return the first normalized subfield value in a record."""
    return _record_text_first(record, tag, code, text_normalizer)


def record_text_values(
    record: ISO2709Record,
    tag: str,
    code: str,
    text_normalizer: TextNormalizer | None = None,
) -> tuple[str, ...]:
    """Return all normalized subfield values in record order."""
    return _record_text_values(record, tag, code, text_normalizer)


def field_text_first(
    field: MARCField,
    code: str,
    text_normalizer: TextNormalizer | None = None,
) -> Optional[str]:
    """Return the first normalized value for a subfield in one field."""
    return _field_text_first(field, code, text_normalizer)


def map_authority_record(
    record: ISO2709Record,
    *,
    preferred_tags: frozenset[str],
    rejected_tag_prefixes: tuple[str, ...] = ("4",),
) -> Optional[dict[str, object]]:
    """Map authority headings and variant fields independently of MARC format."""
    preferred_forms = [
        value.strip()
        for field in record.fields
        if field.tag in preferred_tags
        for value in field.subfields.get("a", [])
        if value.strip()
    ]
    if not preferred_forms:
        return None
    rejected_forms = [
        value.strip()
        for field in record.fields
        if field.tag.startswith(rejected_tag_prefixes)
        for value in field.subfields.get("a", [])
        if value.strip()
    ]
    return {
        "record_type": "authority",
        "authority_id": record.control_fields.get("001"),
        "label": preferred_forms[0],
        "preferred_forms": preferred_forms,
        "rejected_forms": rejected_forms,
        "fields": [
            {
                "tag": field.tag,
                "indicators": field.indicators.strip(),
                "subfields": list(field.subfields.entries),
            }
            for field in record.fields
        ],
    }


_ISO3_TO_ISO2 = {
    "ara": "ar",
    "chi": "zh",
    "zho": "zh",
    "deu": "de",
    "dut": "nl",
    "nld": "nl",
    "eng": "en",
    "fre": "fr",
    "fra": "fr",
    "ger": "de",
    "ita": "it",
    "pol": "pl",
    "por": "pt",
    "rus": "ru",
    "spa": "es",
    "ell": "el",
    "gre": "el",
    "isl": "is",
    "ice": "is",
    "mkd": "mk",
    "mac": "mk",
    "msa": "ms",
    "may": "ms",
    "ron": "ro",
    "rum": "ro",
    "slk": "sk",
    "slo": "sk",
    "sqi": "sq",
    "alb": "sq",
    "hye": "hy",
    "arm": "hy",
    "eus": "eu",
    "baq": "eu",
    "mya": "my",
    "bur": "my",
    "ces": "cs",
    "cze": "cs",
    "kat": "ka",
    "geo": "ka",
    "fas": "fa",
    "per": "fa",
    "bod": "bo",
    "tib": "bo",
    "cym": "cy",
    "wel": "cy",
    "hrv": "hr",
    "scr": "hr",
}


def normalize_iso639_2(language: str) -> str:
    """Normalize an ISO 639-2 language code to lowercase/ISO 639-1 where known."""
    normalized = (language or "").strip().lower()
    return _ISO3_TO_ISO2.get(normalized, normalized)


def normalize_issn(value: str) -> Optional[str]:
    """Normalize an ISSN to ``NNNN-NNNN`` form when its syntax is valid."""
    compact = re.sub(r"[^0-9Xx]", "", value or "").upper()
    if not re.fullmatch(r"[0-9]{7}[0-9X]", compact):
        return None
    return f"{compact[:4]}-{compact[4:]}"


def format_personal_name(surname: Optional[str], forename: Optional[str]) -> Optional[str]:
    if surname and forename:
        return f"{surname}, {forename}"
    return surname or forename


def parse_page_count(value: str) -> Optional[int]:
    for pattern in (
        r"(\d+)\s*p\.",
        r"\[(\d+)\]\s*p\.",
        r"\((\d+)\s*p\.\)",
        r"(\d+)\s+pages?\b",
        r"(\d+)\s+leaves?\b",
    ):
        match = re.search(pattern, value, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return None


def normalize_call_number(value: Optional[str]) -> Optional[str]:
    """Normalize a Dewey/call-number value using MARC-friendly characters."""
    if not value:
        return value
    normalized = unicodedata.normalize("NFD", value)
    without_accents = "".join(
        character for character in normalized if unicodedata.category(character) != "Mn"
    )
    cleaned = re.sub(r"[^A-Z0-9. ]", "", without_accents.upper())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


def parse_iso2709_record(
    record: bytes,
    *,
    encoding: Optional[str] = None,
    strict_length: bool = True,
) -> ISO2709Record:
    """Read ISO 2709 fields without altering fixed data or subfield order.

    If ``encoding`` is omitted (or ``"auto"``), leader position 9 selects
    UTF-8 when it is ``a``. A blank coding scheme is decoded as ASCII only when
    all record data is ASCII; high-bit bytes are rejected rather than silently
    treating MARC-8/another legacy encoding as UTF-8. Pass an explicit codec
    when the provider documents a different character set.
    """
    if len(record) < 25 or not record[:5].isdigit():
        raise MARCRecordError("malformed ISO 2709 record")
    leader = record[:24]
    declared_length = int(record[:5])
    if declared_length > len(record) or (strict_length and declared_length != len(record)):
        raise MARCRecordError("declared ISO 2709 length does not match record bytes")
    if declared_length < 25:
        raise MARCRecordError("invalid ISO 2709 record length")
    effective_record = record[:declared_length]
    try:
        base_address = int(leader[12:17])
        indicator_count = int(leader[10:11])
        subfield_identifier_length = int(leader[11:12])
        field_length_width = int(leader[20:21])
        field_offset_width = int(leader[21:22])
        implementation_width = int(leader[22:23])
    except ValueError as exc:
        raise MARCRecordError("invalid ISO 2709 leader directory map") from exc
    if min(field_length_width, field_offset_width) < 1 or subfield_identifier_length < 1:
        raise MARCRecordError("invalid ISO 2709 leader directory map")
    if not 25 <= base_address < declared_length:
        raise MARCRecordError("invalid ISO 2709 base address")

    if encoding is None or encoding.lower() == "auto":
        character_coding = leader[9:10]
        if character_coding == b"a":
            encoding = "utf-8"
        elif character_coding == b" ":
            if any(byte >= 0x80 for byte in effective_record[base_address:declared_length]):
                raise MARCEncodingError(
                    "leader position 9 does not declare UTF-8 and record contains high-bit bytes; "
                    "MARC-8 is not decoded automatically, configure an explicit decoder"
                )
            encoding = "ascii"
        else:
            raise MARCEncodingError(
                f"unsupported ISO 2709 character coding scheme {character_coding!r}"
            )

    directory_entry_length = 3 + field_length_width + field_offset_width + implementation_width
    directory = effective_record[24 : base_address - 1]
    if not directory or len(directory) % directory_entry_length:
        raise MARCRecordError("malformed ISO 2709 directory entry")

    fields = []
    for offset in range(0, len(directory), directory_entry_length):
        entry = directory[offset : offset + directory_entry_length]
        try:
            tag = entry[:3].decode("ascii")
            length_start = 3
            offset_start = length_start + field_length_width
            field_length = int(entry[length_start:offset_start])
            field_offset = int(entry[offset_start : offset_start + field_offset_width])
        except (UnicodeDecodeError, ValueError) as exc:
            raise MARCRecordError("invalid ISO 2709 directory entry") from exc

        start = base_address + field_offset
        end = start + field_length
        if (
            field_length < 1
            or end > declared_length
            or effective_record[end - 1 : end] != _FIELD_END
        ):
            raise MARCRecordError("invalid ISO 2709 field")
        content = effective_record[start : end - 1]
        try:
            if tag < "010":
                value = content.decode(encoding)
                fields.append(
                    MARCField(tag=tag, indicators="", subfields=MARCSubfields((("_", value),)))
                )
                continue

            if len(content) < indicator_count:
                raise MARCRecordError(f"truncated indicators in ISO 2709 field {tag}")
            indicators = content[:indicator_count].decode("ascii")
            code_length = subfield_identifier_length - 1
            subfields = []
            cursor = indicator_count
            while cursor < len(content):
                if content[cursor : cursor + 1] != _SUBFIELD:
                    raise MARCRecordError(f"malformed subfield delimiter in ISO 2709 field {tag}")
                code_start = cursor + 1
                code_end = code_start + code_length
                if code_end > len(content):
                    raise MARCRecordError(f"truncated subfield code in ISO 2709 field {tag}")
                code = content[code_start:code_end].decode("ascii")
                next_delimiter = content.find(_SUBFIELD, code_end)
                value_end = len(content) if next_delimiter < 0 else next_delimiter
                value = content[code_end:value_end].decode(encoding)
                subfields.append((code, value))
                cursor = value_end
            fields.append(
                MARCField(
                    tag=tag,
                    indicators=indicators,
                    subfields=MARCSubfields(tuple(subfields)),
                )
            )
        except UnicodeDecodeError as exc:
            raise MARCEncodingError(
                f"could not decode ISO 2709 field {tag} using {encoding!r}"
            ) from exc

    try:
        leader_text = leader.decode("ascii")
    except UnicodeDecodeError as exc:
        raise MARCRecordError("non-ASCII bytes in ISO 2709 leader") from exc
    return ISO2709Record(leader=leader_text, fields=tuple(fields))
