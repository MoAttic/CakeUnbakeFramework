"""A pure Python ELF32 reader for linked programs and relocatable objects of either byte order."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

SHT_NULL = 0
SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_RELA = 4
SHT_NOBITS = 8
SHT_REL = 9
SHT_DYNSYM = 11
SHF_WRITE = 1
SHF_ALLOC = 2
SHF_EXECINSTR = 4
PT_LOAD = 1
ET_REL = 1
ET_EXEC = 2

SECTION_TYPES = {
    0: "NULL",
    1: "PROGBITS",
    2: "SYMTAB",
    3: "STRTAB",
    4: "RELA",
    5: "HASH",
    6: "DYNAMIC",
    7: "NOTE",
    8: "NOBITS",
    9: "REL",
    11: "DYNSYM",
    0x70000005: "MIPS_DEBUG",
    0x70000006: "MIPS_REGINFO",
    0x7000000D: "MIPS_OPTIONS",
    0x7000002A: "MIPS_ABIFLAGS",
}
SEGMENT_TYPES = {0: "NULL", 1: "LOAD", 2: "DYNAMIC", 3: "INTERP", 4: "NOTE", 6: "PHDR", 0x70000000: "MIPS_REGINFO"}
BINDS = {0: "LOCAL", 1: "GLOBAL", 2: "WEAK"}
TYPES = {0: "NOTYPE", 1: "OBJECT", 2: "FUNC", 3: "SECTION", 4: "FILE", 5: "COMMON", 6: "TLS"}
SPECIAL_INDEXES = {0: "UND", 0xFFF1: "ABS", 0xFFF2: "COMMON", 0xFF03: "SCOMMON"}
MACHINES = {3: "386", 8: "MIPS", 40: "ARM", 62: "X86_64"}


class ElfError(ValueError):
    """The bytes are not an ELF32 file this reader takes."""


@dataclass(frozen=True)
class Segment:
    index: int
    type: int
    offset: int
    vaddr: int
    paddr: int
    filesz: int
    memsz: int
    flags: int
    align: int

    @property
    def type_name(self) -> str:
        return SEGMENT_TYPES.get(self.type, f"0x{self.type:x}")


@dataclass(frozen=True)
class Section:
    index: int
    name: str
    type: int
    flags: int
    addr: int
    offset: int
    size: int
    link: int
    info: int
    addralign: int
    entsize: int

    @property
    def type_name(self) -> str:
        return SECTION_TYPES.get(self.type, f"0x{self.type:x}")

    @property
    def loaded(self) -> bool:
        return bool(self.flags & SHF_ALLOC)

    @property
    def code(self) -> bool:
        return bool(self.flags & SHF_EXECINSTR)

    @property
    def nobits(self) -> bool:
        return self.type == SHT_NOBITS


@dataclass(frozen=True)
class Symbol:
    table: str
    index: int
    name: str
    value: int
    size: int
    bind: str
    type: str
    other: int
    shndx: int
    section: str


@dataclass(frozen=True)
class Relocation:
    offset: int
    type: int
    symbol: int
    addend: int | None


@dataclass
class Elf:
    """One ELF32 file held in memory. The byte order comes from the identification bytes."""

    data: bytes
    little: bool
    type: int
    machine: int
    entry: int
    flags: int
    ehsize: int
    segments: list[Segment] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)

    @classmethod
    def parse(cls, data: bytes) -> Elf:
        if data[:4] != b"\x7fELF":
            raise ElfError("not an ELF file")
        if data[4] != 1:
            raise ElfError("only ELF32 is read")
        little = data[5] == 1
        end = "<" if little else ">"
        if len(data) < 52:
            raise ElfError("truncated ELF header")
        (etype, machine, _version, entry, phoff, shoff, flags, ehsize, phentsize, phnum, shentsize, shnum, shstrndx) = (
            struct.unpack_from(end + "HHIIIIIHHHHHH", data, 16)
        )
        elf = cls(data=data, little=little, type=etype, machine=machine, entry=entry, flags=flags, ehsize=ehsize)
        for i in range(phnum):
            values = struct.unpack_from(end + "IIIIIIII", data, phoff + i * phentsize)
            elf.segments.append(Segment(i, *values))
        raw: list[tuple[int, ...]] = []
        if shoff:
            for i in range(shnum):
                raw.append(struct.unpack_from(end + "IIIIIIIIII", data, shoff + i * shentsize))
        names_at = raw[shstrndx][4] if shoff and shstrndx < len(raw) else None
        for i, (name_off, stype, sflags, addr, off, size, link, info, align, entsize) in enumerate(raw):
            name = cstring(data, names_at + name_off) if names_at is not None else ""
            elf.sections.append(Section(i, name, stype, sflags, addr, off, size, link, info, align, entsize))
        return elf

    @classmethod
    def read(cls, path: str) -> Elf:
        with open(path, "rb") as handle:
            return cls.parse(handle.read())

    @property
    def end(self) -> str:
        return "<" if self.little else ">"

    @property
    def machine_name(self) -> str:
        return MACHINES.get(self.machine, str(self.machine))

    def section(self, name: str) -> Section | None:
        return next((s for s in self.sections if s.name == name), None)

    def section_bytes(self, section: Section) -> bytes:
        if section.nobits:
            return b""
        return self.data[section.offset : section.offset + section.size]

    def section_at(self, addr: int) -> Section | None:
        for s in self.sections:
            if s.loaded and s.addr <= addr < s.addr + max(s.size, 1):
                return s
        return None

    def offset_of(self, addr: int) -> int | None:
        """The file offset that holds a virtual address, through the loaded segments or the sections."""
        for p in self.segments:
            if p.type == PT_LOAD and p.vaddr <= addr < p.vaddr + p.filesz:
                return p.offset + addr - p.vaddr
        for s in self.sections:
            if s.loaded and not s.nobits and s.addr <= addr < s.addr + s.size:
                return s.offset + addr - s.addr
        return None

    def symbols(self) -> list[Symbol]:
        out: list[Symbol] = []
        for table in self.sections:
            if table.type not in (SHT_SYMTAB, SHT_DYNSYM) or table.link >= len(self.sections):
                continue
            strings = self.sections[table.link]
            for i in range(table.size // 16):
                name_off, value, size, info, other, shndx = struct.unpack_from(
                    self.end + "IIIBBH", self.data, table.offset + i * 16
                )
                if shndx in SPECIAL_INDEXES:
                    section = SPECIAL_INDEXES[shndx]
                elif shndx < len(self.sections):
                    section = self.sections[shndx].name
                else:
                    section = f"0x{shndx:x}"
                out.append(
                    Symbol(
                        table=table.name,
                        index=i,
                        name=cstring(self.data, strings.offset + name_off),
                        value=value,
                        size=size,
                        bind=BINDS.get(info >> 4, str(info >> 4)),
                        type=TYPES.get(info & 0xF, str(info & 0xF)),
                        other=other,
                        shndx=shndx,
                        section=section,
                    )
                )
        return out

    def relocations(self, target: Section) -> list[Relocation]:
        """The REL and RELA entries that patch one section of a relocatable object, in file order."""
        out: list[Relocation] = []
        for rel in self.sections:
            if rel.type not in (SHT_REL, SHT_RELA) or rel.info != target.index:
                continue
            width = 12 if rel.type == SHT_RELA else 8
            for i in range(rel.size // width):
                at = rel.offset + i * width
                if rel.type == SHT_RELA:
                    offset, info, addend = struct.unpack_from(self.end + "IIi", self.data, at)
                    out.append(Relocation(offset, info & 0xFF, info >> 8, addend))
                else:
                    offset, info = struct.unpack_from(self.end + "II", self.data, at)
                    out.append(Relocation(offset, info & 0xFF, info >> 8, None))
        return out


def cstring(data: bytes, offset: int, limit: int = 4096) -> str:
    """The zero terminated text at an offset, read as Latin-1 so every byte keeps its value."""
    if offset >= len(data):
        return ""
    end = data.find(b"\x00", offset, offset + limit)
    return data[offset : (end if end >= 0 else offset + limit)].decode("latin-1")
