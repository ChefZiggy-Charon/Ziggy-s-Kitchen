import struct, zlib

def make_rar(entries):
    """Build a RAR 4.x archive with stored (uncompressed) files: {name: bytes}. No rar program needed."""
    out = bytearray(b"Rar!\x1a\x07\x00")
    body = struct.pack("<BHHHI", 0x73, 0, 13, 0, 0)
    out += struct.pack("<H", zlib.crc32(body) & 0xFFFF) + body
    for name, data in entries.items():
        nm = name.encode("utf-8")
        body = struct.pack("<BHHIIBIIBBHI", 0x74, 0x8000, 32 + len(nm), len(data), len(data), 3,
                           zlib.crc32(data) & 0xFFFFFFFF, 0x5A210000, 20, 0x30, len(nm), 0o100644)
        body += nm
        out += struct.pack("<H", zlib.crc32(body) & 0xFFFF) + body + data
    out += bytes.fromhex("C43D7B00400700")
    return bytes(out)
