"""Check Android and embedded Python ELF libraries in the final APK."""

from collections import Counter
from io import BytesIO
from pathlib import Path
import struct
import sys
import zipfile

PAGE_SIZE = 16 * 1024
ABIS = {"arm64-v8a", "x86_64"}


def check_elf(name, payload):
    if payload[:6] != b"\x7fELF\x02\x01":
        raise ValueError(f"Not a little-endian 64-bit ELF file: {name}")
    start, = struct.unpack_from("<Q", payload, 32)
    step, count = struct.unpack_from("<HH", payload, 54)
    loads = 0
    for number in range(count):
        offset = start + step * number
        kind, _, file_offset, address, _, _, _, align = struct.unpack_from("<IIQQQQQQ", payload, offset)
        if kind == 1:
            loads += 1
            if align < PAGE_SIZE or (address - file_offset) % PAGE_SIZE:
                raise ValueError(f"{name} needs 16 KB alignment, found {align}")
    if not loads:
        raise ValueError(f"Missing loadable segment in {name}")


def check(path: Path):
    libraries = Counter()
    xml = set()
    with zipfile.ZipFile(path) as apk:
        for entry in apk.infolist():
            name = entry.filename
            if name.startswith("lib/") and name.endswith(".so"):
                if entry.compress_type == zipfile.ZIP_STORED:
                    apk.fp.seek(entry.header_offset + 26)
                    name_size, extra_size = struct.unpack("<HH", apk.fp.read(4))
                    if (entry.header_offset + 30 + name_size + extra_size) % PAGE_SIZE:
                        raise ValueError(f"{name} needs 16 KB alignment within the APK")
                check_elf(name, apk.read(entry))
                libraries[name.split("/")[1]] += 1
            elif name.endswith(".imy"):
                with zipfile.ZipFile(BytesIO(apk.read(entry))) as nested:
                    for member in nested.namelist():
                        if not member.endswith(".so"):
                            continue
                        check_elf(f"{name}!{member}", nested.read(member))
                        abi = next(value for value in ABIS if value in name)
                        libraries[abi] += 1
                        if member == "lxml/etree.so":
                            xml.add(abi)
    if xml != ABIS or set(libraries) != ABIS:
        raise ValueError(f"Incomplete package, libraries {libraries}, XML {xml}")
    print(f"{path.name} has 16 KB alignment across {dict(libraries)}")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
