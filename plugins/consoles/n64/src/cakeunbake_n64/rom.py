"""The cartridge image: its three word orders and the fields of its 64 byte header.

The z64 order is the order of record. The other two are turned into it, so every offset and hash is taken over
z64 bytes.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass

from cakeunbake.plugin import PluginError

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


def _swap_halves(data: bytes) -> bytes:
    swapped = bytearray(data)
    swapped[0::2], swapped[1::2] = data[1::2], data[0::2]
    return bytes(swapped)


def _swap_words(data: bytes) -> bytes:
    count = len(data) // 4
    words = struct.unpack(f"<{count}I", data[: count * 4])
    return struct.pack(f">{count}I", *words) + data[count * 4 :]


ORDERS: dict[int, tuple[str, Callable[[bytes], bytes]]] = {
    0x80371240: ("z64", bytes),
    0x37804012: ("v64", _swap_halves),
    0x40123780: ("n64", _swap_words),
}
"""The first big endian word of a dump names its order: the name and the turn into z64."""


def to_z64(data: bytes) -> tuple[bytes, str]:
    """The ROM in z64 order, and the name of the order it came in."""
    if len(data) < BOOT_END:
        raise PluginError("a cartridge ROM holds at least the 4096 byte header and boot block")
    first = struct.unpack_from(">I", data, 0)[0]
    if first not in ORDERS:
        raise PluginError(f"the first word 0x{first:08x} is no cartridge ROM order")
    order, turn = ORDERS[first]
    return turn(data), order


@dataclass(frozen=True)
class RomHeader:
    """The header fields of a z64 image. `name` and `code` are as stored, `name` without its padding."""

    pi: int
    clock_rate: int
    entry: int
    release_word: int
    crc1: int
    crc2: int
    name: str
    code: str
    version: int

    @classmethod
    def read(cls, data: bytes) -> RomHeader:
        pi, clock, entry, release, crc1, crc2 = struct.unpack_from(">IIIIII", data, 0)
        return cls(
            pi=pi,
            clock_rate=clock,
            entry=entry,
            release_word=release,
            crc1=crc1,
            crc2=crc2,
            name=data[0x20:0x34].decode("latin-1").rstrip("\x00 "),
            code=data[0x3B:0x3F].decode("latin-1"),
            version=data[0x3F],
        )

    @property
    def release(self) -> str:
        """The SDK release, such as `2.0L`, or an empty string when the word names none."""
        major, letter = (self.release_word >> 8) & 0xFF, self.release_word & 0xFF
        if not major:
            return ""
        return f"{major // 10}.{major % 10}{chr(letter) if 0x41 <= letter <= 0x5A else ''}"

    @property
    def country(self) -> str:
        return COUNTRIES.get(self.code[3:], self.code[3:])

    @property
    def bus_timing(self) -> dict[str, int]:
        return {
            "release": (self.pi >> 20) & 0xF,
            "page_size": (self.pi >> 16) & 0xF,
            "pulse_width": (self.pi >> 8) & 0xFF,
            "latency": self.pi & 0xFF,
        }
