"""MARC21 and UNIMARC ISO 2709 export helpers."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TypeAlias

from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.utils.serialization import parse_json_list

MARCField: TypeAlias = tuple[str, str, tuple[tuple[str, str], ...]]

_RECORD_END = b"\x1d"
_FIELD_END = b"\x1e"
_SUBFIELD = b"\x1f"

_LANGUAGE_CODES = {
    "aa": "aar",
    "ab": "abk",
    "ae": "ave",
    "af": "afr",
    "ak": "aka",
    "am": "amh",
    "an": "arg",
    "ar": "ara",
    "as": "asm",
    "av": "ava",
    "ay": "aym",
    "az": "aze",
    "ba": "bak",
    "be": "bel",
    "bg": "bul",
    "bh": "bih",
    "bi": "bis",
    "bm": "bam",
    "bn": "ben",
    "bo": "tib",
    "br": "bre",
    "bs": "bos",
    "ca": "cat",
    "ce": "che",
    "ch": "cha",
    "co": "cos",
    "cr": "cre",
    "cs": "cze",
    "cu": "chu",
    "cv": "chv",
    "cy": "wel",
    "da": "dan",
    "de": "ger",
    "dv": "div",
    "dz": "dzo",
    "ee": "ewe",
    "el": "gre",
    "en": "eng",
    "eo": "epo",
    "es": "spa",
    "et": "est",
    "eu": "baq",
    "fa": "per",
    "ff": "ful",
    "fi": "fin",
    "fj": "fij",
    "fo": "fao",
    "fr": "fre",
    "fy": "fry",
    "ga": "gle",
    "gd": "gla",
    "gl": "glg",
    "gn": "grn",
    "gu": "guj",
    "gv": "glv",
    "ha": "hau",
    "he": "heb",
    "hi": "hin",
    "ho": "hmo",
    "hr": "hrv",
    "ht": "hat",
    "hu": "hun",
    "hy": "arm",
    "hz": "her",
    "ia": "ina",
    "id": "ind",
    "ie": "ile",
    "ig": "ibo",
    "ii": "iii",
    "ik": "ipk",
    "io": "ido",
    "is": "ice",
    "it": "ita",
    "iu": "iku",
    "ja": "jpn",
    "jv": "jav",
    "ka": "geo",
    "kg": "kon",
    "ki": "kik",
    "kj": "kua",
    "kk": "kaz",
    "kl": "kal",
    "km": "khm",
    "kn": "kan",
    "ko": "kor",
    "kr": "kau",
    "ks": "kas",
    "ku": "kur",
    "kv": "kom",
    "kw": "cor",
    "ky": "kir",
    "la": "lat",
    "lb": "ltz",
    "lg": "lug",
    "li": "lim",
    "ln": "lin",
    "lo": "lao",
    "lt": "lit",
    "lu": "lub",
    "lv": "lav",
    "mg": "mlg",
    "mh": "mah",
    "mi": "mao",
    "mk": "mac",
    "ml": "mal",
    "mn": "mon",
    "mr": "mar",
    "ms": "may",
    "mt": "mlt",
    "my": "bur",
    "na": "nau",
    "nb": "nob",
    "nd": "nde",
    "ne": "nep",
    "ng": "ndo",
    "nl": "dut",
    "nn": "nno",
    "no": "nor",
    "nr": "nbl",
    "nv": "nav",
    "ny": "nya",
    "oc": "oci",
    "oj": "oji",
    "om": "orm",
    "or": "ori",
    "os": "oss",
    "pa": "pan",
    "pi": "pli",
    "pl": "pol",
    "ps": "pus",
    "pt": "por",
    "qu": "que",
    "rm": "roh",
    "rn": "run",
    "ro": "rum",
    "ru": "rus",
    "rw": "kin",
    "sa": "san",
    "sc": "srd",
    "sd": "snd",
    "se": "sme",
    "sg": "sag",
    "si": "sin",
    "sk": "slo",
    "sl": "slv",
    "sm": "smo",
    "sn": "sna",
    "so": "som",
    "sq": "alb",
    "sr": "srp",
    "ss": "ssw",
    "st": "sot",
    "su": "sun",
    "sv": "swe",
    "sw": "swa",
    "ta": "tam",
    "te": "tel",
    "tg": "tgk",
    "th": "tha",
    "ti": "tir",
    "tk": "tuk",
    "tl": "tgl",
    "tn": "tsn",
    "to": "ton",
    "tr": "tur",
    "ts": "tso",
    "tt": "tat",
    "tw": "twi",
    "ty": "tah",
    "ug": "uig",
    "uk": "ukr",
    "ur": "urd",
    "uz": "uzb",
    "ve": "ven",
    "vi": "vie",
    "vo": "vol",
    "wa": "wln",
    "wo": "wol",
    "xh": "xho",
    "yi": "yid",
    "yo": "yor",
    "za": "zha",
    "zh": "chi",
    "zu": "zul",
}

_LANGUAGE_ALIASES = {
    "ces": "cze",
    "cym": "wel",
    "deu": "ger",
    "ell": "gre",
    "eus": "baq",
    "fas": "per",
    "fra": "fre",
    "hye": "arm",
    "isl": "ice",
    "kat": "geo",
    "mkd": "mac",
    "mri": "mao",
    "msa": "may",
    "mya": "bur",
    "nld": "dut",
    "ron": "rum",
    "slk": "slo",
    "sqi": "alb",
    "zho": "chi",
}

_MARC21_COUNTRY_CODES = {
    "AL": "aa",
    "DZ": "ae",
    "AR": "ag",
    "AM": "ai",
    "AU": "at",
    "AT": "au",
    "AZ": "aj",
    "AG": "aq",
    "BH": "ba",
    "BE": "be",
    "BO": "bo",
    "BR": "bl",
    "BA": "bn",
    "BG": "bu",
    "BY": "bw",
    "CA": "xxc",
    "KH": "cb",
    "CL": "cl",
    "CN": "cc",
    "CO": "ck",
    "CR": "cr",
    "CI": "iv",
    "HR": "ci",
    "CU": "cu",
    "CY": "cy",
    "DK": "dk",
    "EC": "ec",
    "EG": "ua",
    "SV": "es",
    "FI": "fi",
    "FR": "fr",
    "GE": "gs",
    "DE": "gw",
    "GH": "gh",
    "GR": "gr",
    "GT": "gt",
    "HU": "hu",
    "IS": "ic",
    "IN": "ii",
    "ID": "io",
    "IR": "ir",
    "IQ": "iq",
    "IE": "ie",
    "IL": "is",
    "IT": "it",
    "JP": "ja",
    "JO": "jo",
    "KE": "ke",
    "KP": "kn",
    "KR": "ko",
    "KW": "ku",
    "LB": "le",
    "LU": "lu",
    "MX": "mx",
    "MA": "mr",
    "NL": "ne",
    "NZ": "nz",
    "NG": "nr",
    "NO": "no",
    "PK": "pk",
    "PE": "pe",
    "PH": "ph",
    "PL": "pl",
    "PT": "po",
    "RO": "rm",
    "RU": "ru",
    "SA": "su",
    "SG": "si",
    "ZA": "sa",
    "ES": "sp",
    "SE": "sw",
    "CH": "sz",
    "TW": "ch",
    "TH": "th",
    "TR": "tu",
    "UA": "un",
    "GB": "xxk",
    "US": "xxu",
    "VE": "ve",
    "VN": "vm",
}


@dataclass(frozen=True)
class _RecordData:
    record_id: int
    title: str
    subtitle: str
    identifier: tuple[str, str] | None
    authors: tuple[str, ...]
    illustrators: tuple[str, ...]
    publisher: str
    year: str
    language: str
    country_code: str
    medium_type: str
    binding_type: str
    level: str
    target_audience: str
    dewey_number: str
    subjects: tuple[str, ...]
    description: str
    collection: str
    series_number: str
    page_count: int | None
    physical_size: str
    dimensions: str
    has_illustrations: bool


def encode_marc21_record(
    record: BibliographicRecord,
    items: list[Item],
    barcode_prefix: str,
    *,
    branch_code: str,
    default_item_type: str,
    item_type_map: dict[str, str],
) -> bytes:
    """Encode one bibliographic record and its copies as UTF-8 MARC21."""
    data = _record_data(record)
    now = datetime.now(timezone.utc)
    fixed = [" "] * 40
    fixed[:6] = now.strftime("%y%m%d")
    fixed[6] = "s" if data.year else "n"
    if data.year:
        fixed[7:11] = data.year
    else:
        fixed[7:11] = "uuuu"
    fixed[15:18] = f"{_marc21_country_code(data.country_code):<3}"
    if data.has_illustrations:
        fixed[18] = "a"
    if data.language:
        fixed[35:38] = data.language
    fixed[39] = "d"

    fields: list[MARCField] = [
        _control("001", str(data.record_id)),
        _control("003", "BCD"),
        _control("005", now.strftime("%Y%m%d%H%M%S") + ".0"),
        _control("008", "".join(fixed)),
    ]
    if data.identifier:
        tag = "022" if data.identifier[0] == "issn" else "020"
        fields.append(_data(tag, [("a", data.identifier[1])]))
    if data.language:
        fields.append(_data("041", [("a", data.language)]))
    if data.dewey_number:
        fields.append(_data("082", [("a", data.dewey_number)]))
    if data.level:
        fields.append(_data("521", [("a", data.level)], indicators="0 "))
    if data.target_audience:
        fields.append(_data("521", [("a", data.target_audience)]))
    if data.authors:
        fields.append(_data("100", [("a", data.authors[0])], indicators="1 "))
        fields.extend(_data("700", [("a", author)], indicators="1 ") for author in data.authors[1:])
    fields.extend(
        _data("700", [("a", name), ("e", "illustrator")], indicators="1 ")
        for name in data.illustrators
    )

    title_subfields = [("a", data.title)]
    if data.subtitle:
        title_subfields.append(("b", data.subtitle))
    fields.append(_data("245", title_subfields, indicators="10" if data.authors else "00"))
    publication = _publication_subfields(data, "b", "c")
    if publication:
        fields.append(_data("264", publication, indicators=" 1"))
    physical = _physical_subfields(data, "a", "b", "c", "pages")
    if physical:
        fields.append(_data("300", physical))
    if data.binding_type:
        fields.append(_data("563", [("a", data.binding_type)]))
    series = _series_subfields(data, "a", "v")
    if series:
        fields.append(_data("490", series, indicators="0 "))
    fields.extend(
        _data("650", [("a", subject), ("2", "local")], indicators=" 7") for subject in data.subjects
    )
    if data.description:
        fields.append(_data("520", [("a", data.description)], indicators="3 "))
    if data.medium_type:
        fields.append(_data("655", [("a", data.medium_type), ("2", "local")], indicators=" 7"))
    item_type = _item_type_for(data.medium_type, default_item_type, item_type_map)
    fields.extend(
        _item_field(
            item,
            barcode_prefix,
            "952",
            "a",
            "b",
            "c",
            "d",
            "o",
            "p",
            "y",
            "7",
            "x",
            branch_code,
            item_type,
        )
        for item in items
    )
    record_type, bibliographic_level = _leader_codes(data)
    return _encode_iso2709(
        fields, marc21=True, record_type=record_type, bibliographic_level=bibliographic_level
    )


def encode_unimarc_record(
    record: BibliographicRecord,
    items: list[Item],
    barcode_prefix: str,
    *,
    branch_code: str,
    default_item_type: str,
    item_type_map: dict[str, str],
) -> bytes:
    """Encode one bibliographic record and its copies as UTF-8 UNIMARC."""
    data = _record_data(record)
    now = datetime.now(timezone.utc)
    entry_data = now.strftime("%Y%m%d")
    date_data = ("d" + data.year + "    ") if data.year else ("u" + " " * 8)

    fields: list[MARCField] = [
        _control("001", str(data.record_id)),
        _data("100", [("a", entry_data + date_data + "    0frey50      ba")]),
    ]
    if data.identifier:
        tag = "011" if data.identifier[0] == "issn" else "010"
        fields.append(_data(tag, [("a", data.identifier[1])]))
    if data.language:
        fields.append(_data("101", [("a", data.language)]))
    if data.country_code:
        fields.append(_data("102", [("a", data.country_code.upper())]))
    if data.target_audience:
        fields.append(_data("333", [("a", data.target_audience)]))
    if data.level:
        fields.append(_data("333", [("a", data.level)]))

    title_subfields = [("a", data.title)]
    if data.subtitle:
        title_subfields.append(("e", data.subtitle))
    title_subfields.extend(("f", author) for author in data.authors)
    title_subfields.extend(("g", name) for name in data.illustrators)
    fields.append(_data("200", title_subfields, indicators="1 "))
    if data.authors:
        fields.append(_data("700", [("a", data.authors[0]), ("4", "070")], indicators=" 1"))
        fields.extend(
            _data("701", [("a", author), ("4", "070")], indicators=" 1")
            for author in data.authors[1:]
        )
    fields.extend(
        _data("702", [("a", name), ("4", "440")], indicators=" 1") for name in data.illustrators
    )
    publication = _publication_subfields(data, "c", "d")
    if publication:
        fields.append(_data("210", publication))
    if data.binding_type:
        fields.append(_data("300", [("a", data.binding_type)]))
    if data.medium_type:
        fields.append(_data("608", [("a", data.medium_type)]))
    item_type = _item_type_for(data.medium_type, default_item_type, item_type_map)
    physical = _physical_subfields(data, "a", "c", "d", "p.")
    if physical:
        fields.append(_data("215", physical))
    series = _series_subfields(data, "a", "v")
    if series:
        fields.append(_data("225", series))
    if data.dewey_number:
        fields.append(_data("676", [("a", data.dewey_number)]))
    if data.description:
        fields.append(_data("330", [("a", data.description)]))
    fields.extend(_data("606", [("a", subject)], indicators="  ") for subject in data.subjects)
    fields.extend(
        _item_field(
            item,
            barcode_prefix,
            "995",
            "b",
            "c",
            "e",
            "5",
            "k",
            "f",
            "r",
            "o",
            "z",
            branch_code,
            item_type,
        )
        for item in items
    )
    record_type, bibliographic_level = _leader_codes(data)
    return _encode_iso2709(
        fields,
        marc21=False,
        record_type=record_type,
        bibliographic_level=bibliographic_level,
    )


def _record_data(record: BibliographicRecord) -> _RecordData:
    year = record.publication_year
    if year is not None and not 1 <= year <= 9999:
        raise ValueError(f"Publication year is outside MARC's four-digit range: {year}")
    return _RecordData(
        record_id=record.id,
        title=record.title,
        subtitle=record.subtitle or "",
        identifier=_identifier(record.isbn),
        authors=tuple(_json_values(record.authors)),
        illustrators=tuple(_json_values(record.illustrators)),
        publisher=record.publisher or "",
        year=f"{year:04d}" if year else "",
        language=_marc_language(record.language),
        country_code=record.country_code or "",
        medium_type=record.medium_type or "",
        binding_type=record.binding_type or "",
        level=record.level or "",
        target_audience=record.target_audience or "",
        dewey_number=record.dewey_number or "",
        subjects=tuple(_json_values(record.keywords)),
        description=record.description or "",
        collection=record.collection or "",
        series_number=record.series_number or "",
        page_count=record.page_count,
        physical_size=record.physical_size or "",
        dimensions=record.dimensions or "",
        has_illustrations=bool(record.has_illustrations),
    )


def _publication_subfields(
    data: _RecordData, publisher_code: str, year_code: str
) -> list[tuple[str, str]]:
    return [
        (code, value)
        for code, value in ((publisher_code, data.publisher), (year_code, data.year))
        if value
    ]


def _physical_subfields(
    data: _RecordData,
    page_code: str,
    details_code: str,
    size_code: str,
    page_unit: str,
) -> list[tuple[str, str]]:
    subfields = []
    if data.page_count:
        subfields.append((page_code, f"{data.page_count} {page_unit}"))
    if data.has_illustrations:
        subfields.append((details_code, "ill."))
    for size in dict.fromkeys((data.physical_size, data.dimensions)):
        if size:
            subfields.append((size_code, size))
    return subfields


def _series_subfields(data: _RecordData, title_code: str, number_code: str):
    subfields = []
    if data.collection:
        subfields.append((title_code, data.collection))
    if data.series_number:
        subfields.append((number_code, data.series_number))
    return subfields


def _item_field(
    item: Item,
    barcode_prefix: str,
    tag: str,
    home_branch_code: str,
    current_branch_code: str,
    shelf_code: str,
    date_code: str,
    call_number_code: str,
    barcode_code: str,
    item_type_code: str,
    not_for_loan_code: str,
    notes_code: str,
    branch_code: str,
    item_type: str,
) -> MARCField:
    subfields = [
        (home_branch_code, branch_code),
        (current_branch_code, branch_code),
        (not_for_loan_code, "0" if item.loanable else "1"),
    ]
    if item_type:
        subfields.append((item_type_code, item_type))
    if item.shelf_location:
        subfields.append((shelf_code, item.shelf_location))
    if item.acquisition_date:
        subfields.append((date_code, item.acquisition_date.isoformat()))
    if item.call_number:
        subfields.append((call_number_code, item.call_number))
    if item.item_id:
        subfields.append((barcode_code, f"{barcode_prefix}{item.item_id}"))
    if item.funding_source:
        subfields.append((notes_code, f"Funding source: {item.funding_source}"))
    return _data(tag, subfields)


def _identifier(value: str | None) -> tuple[str, str] | None:
    if not value:
        return None
    normalized = value.strip()
    lowered = normalized.lower()
    for prefix in ("isbn:", "issn:"):
        if lowered.startswith(prefix):
            identifier = normalized[len(prefix) :].strip()
            return (prefix[:-1], identifier) if identifier else None
    if not normalized:
        return None
    return "isbn", normalized


def _marc_language(value: str | None) -> str:
    if not value:
        return ""
    normalized = value.strip().lower().replace("_", "-").split("-", 1)[0]
    if normalized in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[normalized]
    if len(normalized) == 3 and normalized.isalpha():
        return normalized
    return _LANGUAGE_CODES.get(normalized, "")


def _marc21_country_code(value: str) -> str:
    return _MARC21_COUNTRY_CODES.get(value.strip().upper(), "xx")


def _item_type_for(medium_type: str, default_item_type: str, item_type_map: dict[str, str]) -> str:
    normalized_map = {key.strip().casefold(): value.strip() for key, value in item_type_map.items()}
    return normalized_map.get(medium_type.strip().casefold(), default_item_type.strip())


def _leader_codes(data: _RecordData) -> tuple[str, str]:
    medium_type = data.medium_type.casefold()
    if data.identifier and data.identifier[0] == "issn":
        bibliographic_level = "s"
    elif any(term in medium_type for term in ("périod", "period", "revue", "magazine")):
        bibliographic_level = "s"
    else:
        bibliographic_level = "m"

    if any(term in medium_type for term in ("dvd", "vidéo", "video", "film", "blu-ray")):
        record_type = "g"
    elif any(term in medium_type for term in ("musique", "musical")):
        record_type = "j"
    elif any(term in medium_type for term in ("audio", "sound", "son", "cd")):
        record_type = "i"
    else:
        record_type = "a"
    return record_type, bibliographic_level


def _json_values(value: str | None) -> list[str]:
    return [entry.strip() for entry in parse_json_list(value) if entry.strip()]


def _control(tag: str, value: str) -> MARCField:
    return tag, "", (("_", value),)


def _data(
    tag: str,
    subfields: list[tuple[str, str]],
    indicators: str = "  ",
) -> MARCField:
    return tag, indicators, tuple((code, value) for code, value in subfields if value)


def _encode_iso2709(
    fields: list[MARCField],
    *,
    marc21: bool,
    record_type: str,
    bibliographic_level: str,
) -> bytes:
    field_data = []
    directory = bytearray()
    offset = 0
    for tag, indicators, subfields in sorted(fields, key=lambda field: field[0]):
        if len(tag) != 3 or not tag.isdigit():
            raise ValueError(f"Invalid MARC field tag: {tag!r}")
        if tag < "010":
            content = subfields[0][1].encode("utf-8")
        else:
            if len(indicators) != 2 or not indicators.isascii():
                raise ValueError(f"Invalid indicators in MARC field {tag}")
            content = indicators.encode("ascii") + b"".join(
                _SUBFIELD + code.encode("ascii") + value.encode("utf-8")
                for code, value in subfields
            )
        if any(
            delimiter in value.encode("utf-8")
            for _, value in subfields
            for delimiter in (_RECORD_END, _FIELD_END, _SUBFIELD)
        ):
            raise ValueError(f"Reserved ISO 2709 delimiter in MARC field {tag}")
        encoded_field = content + _FIELD_END
        if len(encoded_field) > 9999 or offset > 99999:
            raise ValueError("MARC record exceeds ISO 2709 directory limits")
        directory.extend(f"{tag}{len(encoded_field):04d}{offset:05d}".encode("ascii"))
        field_data.append(encoded_field)
        offset += len(encoded_field)

    base_address = 24 + len(directory) + 1
    if base_address > 99999:
        raise ValueError("MARC record exceeds the ISO 2709 directory limits")
    leader = bytearray(b"00000nam a2200000   4500")
    if len(leader) != 24:
        raise ValueError("Invalid ISO 2709 leader template")
    leader[6] = ord(record_type)
    leader[7] = ord(bibliographic_level)
    if marc21:
        leader[18] = ord("c")
    leader[12:17] = f"{base_address:05d}".encode("ascii")
    body = bytearray(
        bytes(leader) + bytes(directory) + _FIELD_END + b"".join(field_data) + _RECORD_END
    )
    if len(body) > 99999:
        raise ValueError("MARC record exceeds the ISO 2709 record length limit")
    body[:5] = f"{len(body):05d}".encode("ascii")
    return bytes(body)
