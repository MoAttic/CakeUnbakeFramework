"""A big endian ELF32 relocatable object that a pass edits in place: its section table, strings and symbols."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import astuple, dataclass
from typing import NamedTuple

from cakeunbake.plugin import PluginError

SECTION = ">IIIIIIIIII"
SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_RELA = 4
SHT_NOBITS = 8
SHT_REL = 9


@dataclass
class Section:
    """One row of the section table, in the order the file stores its fields."""

    name_at: int
    kind: int
    flags: int
    addr: int
    offset: int
    size: int
    link: int
    info: int
    align: int
    entsize: int

    def pack(self) -> bytes:
        return struct.pack(SECTION, *astuple(self))


class Symbol(NamedTuple):
    at: int
    name_at: int
    value: int
    info: int
    section: int


def string(table: bytes | bytearray, at: int) -> str:
    return table[at : table.index(0, at)].decode()


class ElfObject:
    def __init__(self, raw: bytes, path: str) -> None:
        if len(raw) < 52 or raw[:4] != b"\x7fELF" or raw[4] != 1 or raw[5] != 2:
            raise PluginError(f"{path} is not a 32-bit big-endian ELF object")
        self.path = path
        self.data = bytearray(raw)
        self.table_at = struct.unpack_from(">I", raw, 32)[0]
        self.row_size, count, self.names_index = struct.unpack_from(">HHH", raw, 46)
        self.sections = [
            Section(*struct.unpack_from(SECTION, raw, self.table_at + i * self.row_size)) for i in range(count)
        ]

    def body(self, section: Section) -> bytes:
        return bytes(self.data[section.offset : section.offset + section.size])

    @property
    def names(self) -> bytes:
        return self.body(self.sections[self.names_index])

    def name(self, section: Section) -> str:
        return string(self.names, section.name_at)

    def symbols(self, table: Section) -> Iterator[Symbol]:
        for at in range(table.offset, table.offset + table.size, 16):
            name_at, value, _size, info, _other, section = struct.unpack_from(">IIIBBH", self.data, at)
            yield Symbol(at, name_at, value, info, section)

    def relocations(self, table: Section) -> Iterator[tuple[int, int, int]]:
        """Each REL entry as the offset it names, its symbol index and its type."""
        for at in range(table.offset, table.offset + table.size, 8):
            offset, info = struct.unpack_from(">II", self.data, at)
            yield offset, info >> 8, info & 255

    def store(self, index: int) -> None:
        """Write a changed section row back where the file holds it."""
        at = self.table_at + index * self.row_size
        self.data[at : at + 40] = self.sections[index].pack()
