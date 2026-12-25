"""The extracted data files of a splitter, rewritten from the image they were cut from."""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

SPLAT_ROW = re.compile(r"\s+- \[0x([0-9A-Fa-f]+)(?:, (\w+), (\S+))?\]")
SPLAT_START = re.compile(r"\s+start: 0x([0-9A-Fa-f]+)()()")
LABEL = re.compile(r"(?:dlabel|glabel)\s+(\S+)")
OFFSET = re.compile(r"/\* ([0-9A-F]+) [0-9A-F]{8}")


class SplatRow(NamedTuple):
    address: int
    kind: str | None
    name: str | None


class Listing(NamedTuple):
    """What a data file keeps: its include lines, its labels at their offsets and the labels no line follows."""

    includes: list[str]
    labels: list[tuple[int, str]]
    trailing: list[str]


def read_rows(splat: Path) -> list[SplatRow]:
    matches = (SPLAT_ROW.match(line) or SPLAT_START.match(line) for line in splat.read_text("utf-8").splitlines())
    return [SplatRow(int(m.group(1), 16), m.group(2), m.group(3)) for m in matches if m]


def read_listing(source: str) -> Listing:
    """The offset of a label comes from the image column of the line after it."""
    found = Listing([], [], [])
    for line in (raw.strip() for raw in source.splitlines()):
        label = LABEL.match(line)
        at = OFFSET.match(line)
        if label:
            found.trailing.append(label.group(1))
        elif line.startswith(".include"):
            found.includes.append(line)
        elif at and found.trailing:
            found.labels.extend((int(at.group(1), 16), name) for name in found.trailing)
            found.trailing.clear()
    return found


def _bytes(image: bytes, start: int, stop: int) -> list[str]:
    return [
        "    .byte " + ", ".join(f"0x{b:02X}" for b in image[k : min(k + 16, stop)]) for k in range(start, stop, 16)
    ]


def render(listing: Listing, image: bytes, start: int, end: int) -> str:
    """The piece `start` to `end` of the image as byte rows, each label back at its offset."""
    labels = sorted([*listing.labels, *((end, name) for name in listing.trailing)], key=lambda row: row[0])
    out, here = list(listing.includes), start
    for offset, label in labels:
        offset = min(max(offset, start), end)
        out += [*_bytes(image, here, offset), f"dlabel {label}"]
        here = offset
    out += _bytes(image, here, end)
    return "\n".join(out) + "\n"


def fill_data(data_dir: Path, rom: Path, splat: Path) -> int:
    """Rewrite each extracted data file as its image slice, every label kept at its offset.

    A data piece is the image bytes from its address to the next row of the splitter's YAML: the splitter drops string
    padding, a partial last word and whole tiny pieces. Returns the number of files rewritten.
    """
    image = rom.read_bytes()
    written = 0
    for row, following in pairwise(read_rows(splat)):
        if row.kind not in ("data", "rodata") or not row.name:
            continue
        path = data_dir / f"{row.name}.s"
        if path.exists():
            listing = read_listing(path.read_text(encoding="utf-8"))
            path.write_text(render(listing, image, row.address, following.address), encoding="utf-8")
            written += 1
    return written
