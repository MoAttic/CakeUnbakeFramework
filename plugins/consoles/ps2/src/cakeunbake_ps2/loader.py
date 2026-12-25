"""Loading a PlayStation 2 dump: a disc image (ISO 9660 in 2048 or 2352 byte sectors), or the program file alone.

On a disc the program is the file the boot line of SYSTEM.CNF names, unless the project names another.
"""

from __future__ import annotations

import re

from cakeunbake.binary.elf import Elf, ElfError
from cakeunbake.binary.iso9660 import Iso9660, IsoError
from cakeunbake.plugin import PluginError
from cakeunbake.program import Program, Region
from cakeunbake.project import Version

BOOT_LINE = re.compile(r"^\s*BOOT2?\s*=\s*cdrom0?:\\?([^;\s]+)", re.I | re.M)
CODE_SECTIONS = (".text", ".vutext", ".init", ".fini")
EM_MIPS = 8

Container = list[tuple[str, int, str]]
"""The path, size and hash of every file of the disc that held the program."""


def boot_program(disc: Iso9660) -> str:
    match = BOOT_LINE.search(disc.read("SYSTEM.CNF").decode("latin-1"))
    if match is None:
        raise PluginError("SYSTEM.CNF holds no BOOT2 line")
    return match.group(1).replace("\\", "/").lstrip("/")


def _from_disc(dump: bytes, named: str) -> tuple[str, bytes, Container]:
    try:
        disc = Iso9660(dump)
    except IsoError as error:
        raise PluginError(f"the dump is no EE program and no disc: {error}") from error
    chosen = named or boot_program(disc)
    return chosen, disc.read(chosen), [(e.path, e.size, disc.sha256(e)) for e in disc.files()]


def _ee_program(label: str, image: bytes) -> Elf:
    """The ELF of a little endian MIPS program, or a refusal."""
    try:
        elf = Elf.parse(image)
    except ElfError as error:
        raise PluginError(f"{label} is no ELF program: {error}") from error
    if elf.machine != EM_MIPS or not elf.little:
        raise PluginError(f"{label} is no little endian MIPS program")
    return elf


def load(dump: bytes, version: Version) -> Program:
    """The program of a dump, with its loaded sections as regions."""
    lone = dump[:4] == b"\x7fELF"
    label, image, files = (version.program or "program", dump, []) if lone else _from_disc(dump, version.program)
    elf = _ee_program(label, image)
    return Program(
        name=label.rsplit("/", 1)[-1],
        data=image,
        little=True,
        entry=elf.entry,
        regions=[
            Region(s.name, s.offset, s.addr, s.size, code=s.code or s.name in CODE_SECTIONS, nobits=s.nobits)
            for s in elf.sections
            if s.loaded and s.size
        ],
        elf=elf,
        facts=[
            ("program", label),
            ("entry point", f"0x{elf.entry:08x}"),
            ("flags", f"0x{elf.flags:08x}"),
            ("sections", str(len(elf.sections))),
            ("segments", str(len(elf.segments))),
        ],
        container=files,
    )
