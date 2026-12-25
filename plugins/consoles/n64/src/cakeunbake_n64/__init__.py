"""The Nintendo 64 console plugin: a cartridge ROM, the VR4300 o32 ABI, IDO and GCC toolchains and libultra.

The hash of record (SHA-1) is taken over z64 bytes. The cartridge holds no section table: the project file names
the segments of each version, and without them the code after the boot block reads as one region that loads at the
entry point. A segment that exists only inside an RNC block names the block by `rnc`, and is unpacked with both
CRCs checked.
"""

from __future__ import annotations

import argparse
from typing import Any, ClassVar

from cakeunbake.plugin import Abi, ConsolePlugin, Library, PluginError
from cakeunbake.program import Program, Region
from cakeunbake.project import Version
from cakeunbake_n64 import cli
from cakeunbake_n64.packed import unpack_packed
from cakeunbake_n64.rom import BOOT_END, HEADER_SIZE, RomHeader, to_z64


def _cartridge_regions(version: Version, size: int, entry: int) -> list[Region]:
    """The header and boot block, then the segments of the version or the one region at the entry point."""
    regions = [
        Region("header", 0, 0xB0000000, HEADER_SIZE, code=False),
        Region("boot", HEADER_SIZE, 0xA4000040, BOOT_END - HEADER_SIZE, code=False),
    ]
    if not version.segments:
        return [*regions, Region("main", BOOT_END, entry, size - BOOT_END, code=True)]
    for segment in version.segments:
        if not 0 <= segment.rom <= segment.end <= size:
            raise PluginError(f"segment {segment.name} lies outside the ROM")
        regions.append(Region(segment.name, segment.rom, segment.vram, segment.end - segment.rom, code=segment.code))
    return regions


class N64Plugin(ConsolePlugin):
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

    def register_cli(self, subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
        cli.register(subparsers)

    def image_name(self, version: Version, program: Program) -> str:
        if not version.image:
            raise PluginError(
                f"version {version.name}: the rebuilt image has no file name; set image in its [[version]] table "
                "or in [build] of cakeunbake.toml"
            )
        return version.image

    def header(self, version: Version, program: Program, title: str) -> dict[str, Any]:
        head = RomHeader.read(program.data)
        return {
            "bytes": BOOT_END,
            "pi": head.bus_timing,
            "clock_rate": head.clock_rate,
            "entry_point": head.entry,
            "release": head.release,
            "crc1": head.crc1,
            "crc2": head.crc2,
            "name": head.name or title,
            "game_id": head.code.rstrip("\x00 "),
            "country": head.country,
            "version": head.version,
        }

    def unpack(self, dump: bytes, version: Version) -> Program:
        data, order = to_z64(dump)
        head = RomHeader.read(data)
        regions = _cartridge_regions(version, len(data), head.entry)
        facts = [
            ("order", order),
            ("title", head.name),
            ("game code", head.code),
            ("revision", str(head.version)),
            ("entry point", f"0x{head.entry:08x}"),
            ("checksum", f"0x{head.crc1:08x}"),
        ]
        packed, packed_spans = unpack_packed(data, version, regions)
        return Program(
            name=head.name or "cartridge",
            data=data,
            little=False,
            entry=head.entry,
            regions=regions,
            facts=facts,
            packed=packed,
            packed_spans=packed_spans,
        )


plugin = N64Plugin()
