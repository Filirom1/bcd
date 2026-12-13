"""Small ISO 2709 builder shared by catalogue parser tests."""


def make_iso2709_record(fields, *, encoding="utf-8", leader=None) -> bytes:
    if leader is None:
        leader = bytearray(b"00000nam  2200000   4500")
        if encoding.lower().replace("_", "-") in {"utf-8", "utf8"}:
            leader[9] = ord("a")
    else:
        leader = bytearray(leader.encode("ascii") if isinstance(leader, str) else leader)
    if len(leader) != 24:
        raise ValueError("ISO 2709 leader must be exactly 24 bytes")

    field_length_width = int(chr(leader[20]))
    field_offset_width = int(chr(leader[21]))
    implementation_width = int(chr(leader[22]))
    directory = bytearray()
    field_data = bytearray()
    for tag, indicators, subfields in fields:
        if tag < "010":
            content = subfields[0][1].encode(encoding)
        else:
            content = indicators.encode("ascii") + b"".join(
                b"\x1f" + code.encode("ascii") + value.encode(encoding) for code, value in subfields
            )
        content += b"\x1e"
        directory_entry = (
            tag.encode("ascii")
            + f"{len(content):0{field_length_width}d}{len(field_data):0{field_offset_width}d}".encode()
            + b"0" * implementation_width
        )
        directory.extend(directory_entry)
        field_data.extend(content)

    directory.append(0x1E)
    base_address = 24 + len(directory)
    record = leader + directory + field_data + b"\x1d"
    record[:5] = f"{len(record):05d}".encode("ascii")
    record[12:17] = f"{base_address:05d}".encode("ascii")
    return bytes(record)
