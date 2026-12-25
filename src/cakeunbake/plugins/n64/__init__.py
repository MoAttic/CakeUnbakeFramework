"""The Nintendo 64 plugin: a cartridge ROM, the VR4300 o32 ABI, IDO and GCC toolchains and the libultra SDK.

A ROM comes in three word orders. The z64 order is the order of record and the other two are turned into it with
the turn named in the report, so the hash of record (SHA-1) is always taken over z64 bytes. The cartridge holds no
section table: the project file names the segments of each version, and without them the code after the boot
block reads as one region that loads at the entry point. A segment that exists only inside an RNC block names
the block by `rnc`, and is unpacked with both CRCs checked.
"""

from __future__ import annotations

import struct
from typing import Any, ClassVar

from cakeunbake.codecs import rnc
from cakeunbake.plugin import Abi, Library, Plugin, PluginError
from cakeunbake.program import Packed, Program, Region
from cakeunbake.project import Version

Z64 = 0x80371240
V64 = 0x37804012
N64 = 0x40123780
HEADER_SIZE = 0x40
BOOT_END = 0x1000
COUNTRIES = {
    "A": "All",
    "D": "Germany",
    "E": "North America",
    "F": "France",
    "I": "Italy",
    "J": "Japan",
    "P": "Europe",
    "S": "Spain",
    "U": "Australia",
    "X": "Europe",
    "Y": "Europe",
}


def to_z64(data: bytes) -> tuple[bytes, str]:
    """The ROM in z64 order, and the name of the order it came in."""
    if len(data) < BOOT_END:
        raise PluginError("a cartridge ROM holds at least the 4096 byte header and boot block")
    first = struct.unpack_from(">I", data, 0)[0]
    if first == Z64:
        return data, "z64"
    if first == V64:
        swapped = bytearray(data)
        swapped[0::2], swapped[1::2] = data[1::2], data[0::2]
        return bytes(swapped), "v64"
    if first == N64:
        count = len(data) // 4
        words = struct.unpack(f"<{count}I", data[: count * 4])
        return struct.pack(f">{count}I", *words) + data[count * 4 :], "n64"
    raise PluginError(f"the first word 0x{first:08x} is no cartridge ROM order")


def unpack_packed(data: bytes, version: Version, regions: list[Region]) -> tuple[list[Packed], list[tuple[int, int]]]:
    """The segments of a version that are held in RNC blocks of the z64 image, and the image span of each block."""
    blocks: dict[int, bytes] = {}
    spans: dict[int, tuple[int, int]] = {}
    out: list[Packed] = []
    taken = list(regions)
    for segment in version.packed:
        if segment.rnc not in blocks:
            try:
                blocks[segment.rnc] = rnc.unpack(data[segment.rnc :])
                block_size = rnc.stream_size(data[segment.rnc :])
            except rnc.RncError as error:
                raise PluginError(f"segment {segment.name}: RNC block at 0x{segment.rnc:x}: {error}") from error
            spans[segment.rnc] = (segment.rnc, segment.rnc + block_size)
        block = blocks[segment.rnc]
        if segment.at + segment.size > len(block):
            raise PluginError(f"segment {segment.name} lies outside the {len(block)} unpacked bytes of its block")
        region = Region(segment.name, segment.rnc, segment.vram, segment.size, code=segment.code, nobits=True)
        clash = next((r for r in taken if r.vaddr < region.end and region.vaddr < r.end), None)
        if clash is not None:
            raise PluginError(f"segment {segment.name} loads over segment {clash.name}")
        taken.append(region)
        out.append(Packed(region, block[segment.at : segment.at + segment.size]))
    return out, sorted(spans.values())


class N64Plugin(Plugin):
    name = "n64"
    title = "Nintendo 64"
    hash_algorithm = "sha1"
    abi = Abi(name="o32", processor="vr4300", little=False, pointer_bits=32, register_bits=64)
    families: ClassVar[dict[str, tuple[str, ...]]] = {
        "ido": ("-c", "-G0", "-non_shared", "-mips2", "-Xcpluscomm"),
        "gcc": ("-G0", "-mips3", "-mgp32", "-mfp32", "-EB", "-mabi=32", "-fno-PIC", "-mno-abicalls"),
    }
    asflags = ("-EB", "-march=vr4300", "-mabi=32", "-G0", "--no-pad-sections")
    libraries = (
        Library(
            folder="lib/ultra",
            names=("bcopy", "bzero", "bcmp", "sprintf", "_Printf", "_Litob", "_Ldtob", "sqrtf", "sinf", "cosf"),
            patterns=(r"^(__)?os[A-Z]", r"^gu[A-Z]", r"^gsp[A-Z]", r"^(n_)?al[A-Z]", r"^__u?ll", r"^_Ld"),
            path_marks=("libultra/", "ultra/src/", "PR/"),
        ),
        Library(folder="lib/nusys", patterns=(r"^nu[A-Z]",), path_marks=("nusys/",)),
    )

    def image_name(self, version: Version, program: Program) -> str:
        if not version.image:
            raise PluginError(
                f"version {version.name}: the rebuilt image has no file name; set image in its [[version]] table "
                "or in [build] of cakeunbake.toml"
            )
        return version.image

    def header(self, version: Version, program: Program, title: str) -> dict[str, Any]:
        data = program.data
        pi, clock, entry, release, crc1, crc2 = struct.unpack_from(">IIIIII", data, 0)
        major, letter = (release >> 8) & 0xFF, release & 0xFF
        code = data[0x3E:0x3F].decode("latin-1")
        return {
            "bytes": BOOT_END,
            "pi": {
                "release": (pi >> 20) & 0xF,
                "page_size": (pi >> 16) & 0xF,
                "pulse_width": (pi >> 8) & 0xFF,
                "latency": pi & 0xFF,
            },
            "clock_rate": clock,
            "entry_point": entry,
            "release": f"{major // 10}.{major % 10}{chr(letter) if 0x41 <= letter <= 0x5A else ''}" if major else "",
            "crc1": crc1,
            "crc2": crc2,
            "name": data[0x20:0x34].decode("latin-1").rstrip("\x00 ") or title,
            "game_id": data[0x3B:0x3F].decode("latin-1").rstrip("\x00 "),
            "country": COUNTRIES.get(code, code),
            "version": data[0x3F],
        }

    def unpack(self, dump: bytes, version: Version) -> Program:
        data, order = to_z64(dump)
        title = data[0x20:0x34].decode("latin-1").rstrip("\x00 ")
        code = data[0x3B:0x3F].decode("latin-1")
        entry = struct.unpack_from(">I", data, 0x08)[0]
        regions = [
            Region("header", 0, 0xB0000000, HEADER_SIZE, code=False),
            Region("boot", HEADER_SIZE, 0xA4000040, BOOT_END - HEADER_SIZE, code=False),
        ]
        if version.segments:
            for segment in version.segments:
                if not 0 <= segment.rom <= segment.end <= len(data):
                    raise PluginError(f"segment {segment.name} lies outside the ROM")
                regions.append(
                    Region(segment.name, segment.rom, segment.vram, segment.end - segment.rom, code=segment.code)
                )
        else:
            regions.append(Region("main", BOOT_END, entry, len(data) - BOOT_END, code=True))
        facts = [
            ("order", order),
            ("title", title),
            ("game code", code),
            ("revision", str(data[0x3F])),
            ("entry point", f"0x{entry:08x}"),
            ("checksum", f"0x{struct.unpack_from('>I', data, 0x10)[0]:08x}"),
        ]
        packed, packed_spans = unpack_packed(data, version, regions)
        return Program(
            name=title or "cartridge",
            data=data,
            little=False,
            entry=entry,
            regions=regions,
            facts=facts,
            packed=packed,
            packed_spans=packed_spans,
        )


plugin = N64Plugin()
