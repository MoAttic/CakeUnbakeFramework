"""The program a console plugin unpacks from a dump: its bytes, its regions and the facts of its header."""

from __future__ import annotations

from dataclasses import dataclass, field

from cakeunbake.binary.elf import Elf


@dataclass(frozen=True)
class Region:
    """A run of the program that loads at an address. `nobits` regions take memory and no bytes of the image."""

    name: str
    offset: int
    vaddr: int
    size: int
    code: bool
    nobits: bool = False

    @property
    def end(self) -> int:
        return self.vaddr + self.size

    def holds(self, vaddr: int) -> bool:
        return self.vaddr <= vaddr < self.vaddr + self.size


@dataclass(frozen=True)
class Packed:
    """Program code or data the image holds only compressed: the region it loads as and its unpacked bytes.

    The region is `nobits`, as it has no bytes of the image of its own: `offset` is where the compressed block starts.
    """

    region: Region
    data: bytes


@dataclass
class Program:
    """What the framework reads and rebuilds. `data` is the whole image whose hash is the hash of record."""

    name: str
    data: bytes
    little: bool
    entry: int
    regions: list[Region]
    elf: Elf | None = None
    facts: list[tuple[str, str]] = field(default_factory=list)
    container: list[tuple[str, int, str]] = field(default_factory=list)
    packed: list[Packed] = field(default_factory=list)
    packed_spans: list[tuple[int, int]] = field(default_factory=list)
    """The image spans `[start, end)` of the compressed blocks that hold `packed`."""

    def region_at(self, vaddr: int) -> Region | None:
        return next((r for r in self.regions if r.holds(vaddr)), None)

    def offset_of(self, vaddr: int) -> int | None:
        region = self.region_at(vaddr)
        if region is None or region.nobits:
            return None
        return region.offset + vaddr - region.vaddr

    def read(self, vaddr: int, size: int) -> bytes:
        for packed in self.packed:
            if packed.region.holds(vaddr):
                at = vaddr - packed.region.vaddr
                return packed.data[at : at + size]
        offset = self.offset_of(vaddr)
        if offset is None:
            raise ValueError(f"0x{vaddr:08x} is in no region with bytes")
        return self.data[offset : offset + size]

    def code_regions(self) -> list[Region]:
        return [r for r in self.regions if r.code and not r.nobits]
