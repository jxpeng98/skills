"""Check the DOS signature, PE signature, AMD64 machine and PE32+ optional-header magic."""
import argparse
import struct
from pathlib import Path


def is_x64(path):
    with path.open("rb") as f:
        header = f.read(64)
        if len(header) < 64 or header[:2] != b"MZ":
            return False
        offset, = struct.unpack_from("<I", header, 60)
        if offset < 64:
            return False
        f.seek(offset)
        pe = f.read(26)
        return (len(pe) == 26 and pe[:6] == b"PE\0\0\x64\x86"
                and int.from_bytes(pe[20:22], "little") >= 2 and pe[24:26] == b"\x0b\x02")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binaries", nargs="+", type=Path)
    for path in p.parse_args().binaries:
        if not is_x64(path):
            p.exit(1, f"{path}: expected Windows AMD64 PE32+ headers\n")
