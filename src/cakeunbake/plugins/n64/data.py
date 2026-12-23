"""Passes over extracted data files and the symbol lists a splitter reads."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby, pairwise
from operator import attrgetter
from pathlib import Path

from cakeunbake.plugin import PluginError

SPLAT_ROW = re.compile(r"\s+- \[0x([0-9A-Fa-f]+)(?:, (\w+), (\S+))?\]")
SPLAT_START = re.compile(r"\s+start: 0x([0-9A-Fa-f]+)()()")
LABEL = re.compile(r"(?:dlabel|glabel)\s+(\S+)")
OFFSET = re.compile(r"/\* ([0-9A-F]+) [0-9A-F]{8}")
DEFINITION = re.compile(r"\s*(\S+)\s*=\s*(0x[\da-fA-F]+)\s*;\s*")
ATTRIBUTE = re.compile(r"(\w+):([^\s]+)")


def fill_data(data_dir: Path, rom: Path, splat: Path) -> int:
    """Rewrite each extracted data file as its image slice, every label kept at its offset.

    A data piece is the image bytes from its address to the next row of the splitter's YAML: the splitter drops string
    padding, a partial last word and whole tiny pieces. The offset of a label comes from the image column of the line
    after it. Returns the number of files rewritten.
    """
    image = rom.read_bytes()
    rows: list[tuple[int, str | None, str | None]] = []
    for line in splat.read_text(encoding="utf-8").splitlines():
        m = SPLAT_ROW.match(line) or SPLAT_START.match(line)
        if m:
            rows.append((int(m.group(1), 16), m.group(2), m.group(3)))
    written = 0
    for (start, kind, name), (end, _, _) in pairwise(rows):
        if kind not in ("data", "rodata") or not name:
            continue
        path = data_dir / f"{name}.s"
        if not path.exists():
            continue
        head: list[str] = []
        labels: list[tuple[int, str]] = []
        waiting: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            m = LABEL.match(text)
            at = OFFSET.match(text)
            if m:
                waiting.append(m.group(1))
            elif text.startswith(".include"):
                head.append(text)
            elif at and waiting:
                labels += [(int(at.group(1), 16), n) for n in waiting]
                waiting = []
        labels += [(end, n) for n in waiting]
        out, here = head, start
        for offset, label in [*sorted(labels, key=lambda row: row[0]), (end, None)]:
            offset = min(max(offset, start), end)
            out += [
                "    .byte " + ", ".join(f"0x{b:02X}" for b in image[k : min(k + 16, offset)])
                for k in range(here, offset, 16)
            ]
            out += [f"dlabel {label}"] if label else []
            here = offset
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
        written += 1
    return written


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


def splat_check(files: Iterable[Path]) -> Iterator[Overlap]:
    """Symbols whose address starts inside another declared symbol of the same segment and address mapping.

    A line is `name = 0xADDRESS; // key:value ...`. The keys `segment`, `size` and `rom` place a symbol, and
    `ignore:true` or `absolute:true` leave it out. A different image to address mapping can reuse the same
    virtual addresses, so symbols group by segment and by the offset between image and address.
    """
    groups: dict[tuple[str | None, int | None], list[Symbol]] = defaultdict(list)
    for path in files:
        for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            definition, _, comment = text.partition("//")
            if not definition.strip():
                continue
            match = DEFINITION.fullmatch(definition)
            if match is None:
                raise PluginError(f"{path}:{line}: invalid symbol definition")
            name, value = match.groups()
            attrs = dict(ATTRIBUTE.findall(comment))
            if attrs.get("ignore") == "true" or attrs.get("absolute") == "true":
                continue
            address = int(value, 16)
            mapping = address - int(attrs["rom"], 0) if "rom" in attrs else None
            groups[attrs.get("segment"), mapping].append(
                Symbol(path, line, name, address, int(attrs.get("size", "0"), 0))
            )
    for symbols in groups.values():
        owner: Symbol | None = None
        owner_end = 0
        by_address = attrgetter("address")
        for address, entries in groupby(sorted(symbols, key=by_address), key=by_address):
            # Check the entire group before allowing a same-start symbol to own a range.
            at_address = list(entries)
            if owner is not None and address < owner_end:
                for symbol in at_address:
                    yield Overlap(symbol, owner)
            largest = max(at_address, key=attrgetter("size"))
            if largest.size and address + largest.size > owner_end:
                owner = largest
                owner_end = address + largest.size
