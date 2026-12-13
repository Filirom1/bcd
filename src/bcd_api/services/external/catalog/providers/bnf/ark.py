"""BnF ARK and cover metadata shared by its SRU and Z39.50 adapters."""

import re
from typing import Optional
from urllib.parse import urlencode

from marc_records import ISO2709Record

BNF_COVER_IMAGE_URL = "https://openapi.bnf.fr/couverture/image/image/recupererImage"
BNF_ARK_PATTERN = re.compile(r"ark:/12148/cb\d{8}[0-9a-z]", re.IGNORECASE)


def bnf_cover_image_url(ark: str) -> str:
    """Build the BnF image endpoint URL for a notice ARK."""
    query = urlencode({"idArk": ark, "couverture": "1"})
    return f"{BNF_COVER_IMAGE_URL}?{query}"


def bnf_record_ark(record: ISO2709Record) -> Optional[str]:
    control_003 = next(
        (
            value
            for field in record.fields
            if field.tag == "003"
            for value in field.subfields.get("_", [])
        ),
        "",
    )
    match = BNF_ARK_PATTERN.search(control_003)
    return match.group(0) if match else None


def bnf_cover_from_iso2709(record: ISO2709Record) -> Optional[str]:
    ark = bnf_record_ark(record)
    if ark is None:
        return None
    for field in record.fields:
        if field.tag != "856" or len(field.indicators) < 2 or field.indicators[1] != "2":
            continue
        label = next(iter(field.subfields.get("b", [])), "").strip().casefold()
        resource_id = next(iter(field.subfields.get("u", [])), "").strip()
        if label == "première de couverture" and resource_id:
            return bnf_cover_image_url(ark)
    return None


def add_bnf_metadata(
    record: ISO2709Record,
    mapped: Optional[dict],
    *,
    country_code_is_iso: bool = False,
    include_cover: bool = True,
) -> Optional[dict]:
    """Add vendor metadata and format-aware country conversion to a mapping."""
    if mapped is None:
        return None
    marc_country = mapped.pop("marc_country_code", None)
    if country_code_is_iso and marc_country and len(marc_country) == 2 and marc_country.isalpha():
        mapped["country_code"] = marc_country.upper()
    elif marc_country:
        mapped["marc_country_code"] = marc_country

    ark = bnf_record_ark(record)
    if ark:
        mapped["ark"] = ark
    if include_cover and (cover_url := bnf_cover_from_iso2709(record)):
        mapped["cover_url"] = cover_url
    return mapped
