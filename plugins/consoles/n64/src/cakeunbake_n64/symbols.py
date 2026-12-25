"""The symbol lists a splitter reads: a symbol that starts inside another one is reported."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby
from operator import attrgetter
from pathlib import Path

from cakeunbake.plugin import PluginError

DEFINITION = re.compile(r"\s*(\S+)\s*=\s*(0x[\da-fA-F]+)\s*;\s*")
ATTRIBUTE = re.compile(r"(\w+):([^\s]+)")

Space = tuple[str | None, int | None]
"""Symbols share a space by segment and by the offset between image and address."""


@dataclass(frozen=True)
class Symbol:
    path: Path
    line: int
    name: str
    address: int
    size: int


@dataclass(frozen=True)
class Overlap:
    symbol: Symbol
    owner: Symbol

    def text(self) -> str:
        s, o = self.symbol, self.owner
        return (
            f"{s.path}:{s.line}: {s.name} at {s.address:#x} is inside {o.name} at {o.address:#x} in {o.path}:{o.line}"
        )


def read_symbols(path: Path) -> Iterator[tuple[Space, Symbol]]:
    """Each placed symbol of a list whose lines read `name = 0xADDRESS; // key:value ...`.

    The keys `segment`, `size` and `rom` place a symbol, and `ignore:true` or `absolute:true` leave it out.
    """
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        definition, _, comment = line.partition("//")
        if not definition.strip():
            continue
        match = DEFINITION.fullmatch(definition)
        if match is None:
            raise PluginError(f"{path}:{number}: invalid symbol definition")
        attrs = dict(ATTRIBUTE.findall(comment))
        if "true" in (attrs.get("ignore"), attrs.get("absolute")):
            continue
        address = int(match.group(2), 16)
        mapping = address - int(attrs["rom"], 0) if "rom" in attrs else None
        symbol = Symbol(path, number, match.group(1), address, int(attrs.get("size", "0"), 0))
        yield (attrs.get("segment"), mapping), symbol


def overlaps(symbols: Iterable[Symbol]) -> Iterator[Overlap]:
    """The symbols of one space that start inside the range an earlier one declares."""
    by_address = attrgetter("address")
    owner: Symbol | None = None
    for address, entries in groupby(sorted(symbols, key=by_address), key=by_address):
        # the whole group is checked before a symbol of the same start may own a range
        together = list(entries)
        end = owner.address + owner.size if owner else 0
        if owner is not None and address < end:
            yield from (Overlap(symbol, owner) for symbol in together)
        largest = max(together, key=attrgetter("size"))
        if largest.size and address + largest.size > end:
            owner = largest


def splat_check(files: Iterable[Path]) -> Iterator[Overlap]:
    """Symbols whose address starts inside another declared symbol of the same segment and address mapping."""
    spaces: dict[Space, list[Symbol]] = defaultdict(list)
    for path in files:
        for space, symbol in read_symbols(path):
            spaces[space].append(symbol)
    for symbols in spaces.values():
        yield from overlaps(symbols)
