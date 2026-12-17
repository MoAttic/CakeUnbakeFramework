"""The PlayStation 2 plugin: an EE program on a disc, the R5900 EABI, the EE GCC toolchain and the Sony SDK.

A dump is the disc image (ISO 9660 in 2048 or 2352 byte sectors) or the program file alone. On a disc the program
is the file the boot line of SYSTEM.CNF names, unless the project names another. The image of record is the
program, and its hash of record is SHA-256.
"""

from __future__ import annotations

import re
from typing import ClassVar

from cakeunbake.binary.elf import Elf, ElfError
from cakeunbake.binary.iso9660 import Iso9660, IsoError
from cakeunbake.plugin import Abi, Library, Plugin, PluginError
from cakeunbake.program import Program, Region
from cakeunbake.project import Version

BOOT_LINE = re.compile(r"^\s*BOOT2?\s*=\s*cdrom0?:\\?([^;\s]+)", re.I | re.M)
CODE_SECTIONS = (".text", ".vutext", ".init", ".fini")


def boot_program(disc: Iso9660) -> str:
    conf = disc.read("SYSTEM.CNF").decode("latin-1")
    match = BOOT_LINE.search(conf)
    if match is None:
        raise PluginError("SYSTEM.CNF holds no BOOT2 line")
    return match.group(1).replace("\\", "/").lstrip("/")


class Ps2Plugin(Plugin):
    name = "ps2"
    title = "PlayStation 2"
    hash_algorithm = "sha256"
    abi = Abi(name="eabi", processor="r5900", little=True, pointer_bits=32, register_bits=128)
    families: ClassVar[dict[str, tuple[str, ...]]] = {
        "ee-gcc": ("-G0", "-EL", "-mips3", "-mcpu=r5900", "-mabi=eabi"),
        "gcc": ("-G0", "-EL", "-march=r5900", "-mabi=eabi", "-fno-PIC", "-mno-abicalls"),
    }
    asflags = ("-EL", "-march=r5900", "-mabi=eabi", "-G0", "--no-pad-sections")
    libraries = (
        Library(
            folder="lib/sce",
            patterns=(r"^_?sce[A-Z]", r"^isce[A-Z]", r"^_?Sif[A-Z]", r"^_?iSif[A-Z]"),
            path_marks=("sce/ee/", "../sce/", "../"),
        ),
        Library(folder="lib/newlib", path_marks=("newlib/",)),
        Library(
            folder="lib/gcc",
            names=("__divdi3", "__udivdi3", "__moddi3", "__umoddi3", "__muldi3", "__ashldi3", "__lshrdi3"),
            patterns=(r"^__(float|fix|pack|unpack|neg|add|sub|mul|div|cmp|eq|ne|lt|le|gt|ge)[a-z]*[sd]f",),
            path_marks=("gcc/", "libgcc"),
        ),
    )

    def image_name(self, version: Version, program: Program) -> str:
        return program.name

    def unpack(self, dump: bytes, version: Version) -> Program:
        container: list[tuple[str, int, str]] = []
        name = version.program or "program"
        data = dump
        if dump[:4] != b"\x7fELF":
            try:
                disc = Iso9660(dump)
            except IsoError as error:
                raise PluginError(f"the dump is no EE program and no disc: {error}") from error
            name = version.program or boot_program(disc)
            data = disc.read(name)
            container = [(e.path, e.size, disc.sha256(e)) for e in disc.files()]
        try:
            elf = Elf.parse(data)
        except ElfError as error:
            raise PluginError(f"{name} is no ELF program: {error}") from error
        if elf.machine != 8 or not elf.little:
            raise PluginError(f"{name} is no little endian MIPS program")
        regions = [
            Region(s.name, s.offset, s.addr, s.size, code=s.code or s.name in CODE_SECTIONS, nobits=s.nobits)
            for s in elf.sections
            if s.loaded and s.size
        ]
        facts = [
            ("program", name),
            ("entry point", f"0x{elf.entry:08x}"),
            ("flags", f"0x{elf.flags:08x}"),
            ("sections", str(len(elf.sections))),
            ("segments", str(len(elf.segments))),
        ]
        return Program(
            name=name.rsplit("/", 1)[-1],
            data=data,
            little=True,
            entry=elf.entry,
            regions=regions,
            elf=elf,
            facts=facts,
            container=container,
        )


plugin = Ps2Plugin()
