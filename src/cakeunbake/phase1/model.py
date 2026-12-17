"""The tracked map of a version: `versions/<v>/units.tsv` and `versions/<v>/symbols.tsv`.

A unit is one source file of the original: a path, the region it sits in and its address range. A symbol is a
function or a datum with its address, size and unit. Both files are plain tables a person can read and edit, and
the recipes of Phase 2 rewrite them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from cakeunbake import tsv

UNIT_COLUMNS = ("path", "region", "start", "end", "kind")
SYMBOL_COLUMNS = ("name", "address", "size", "kind", "unit")
SOURCE_SUFFIXES = (".c", ".cpp", ".cc", ".cxx", ".s", ".S")


@dataclass(frozen=True)
class Unit:
    path: str
    region: str
    start: int
    end: int
    kind: str

    @property
    def stem(self) -> str:
        root, suffix = os.path.splitext(self.path)
        return root if suffix in (*SOURCE_SUFFIXES, ".dsm", ".vsm", ".asm") else self.path

    def holds(self, address: int) -> bool:
        return self.start <= address < self.end


@dataclass(frozen=True)
class Symbol:
    name: str
    address: int
    size: int
    kind: str
    unit: str


def units_path(version_dir: Path) -> Path:
    return version_dir / "units.tsv"


def symbols_path(version_dir: Path) -> Path:
    return version_dir / "symbols.tsv"


def write_units(version_dir: Path, units: list[Unit]) -> None:
    tsv.write(
        units_path(version_dir),
        UNIT_COLUMNS,
        [(u.path, u.region, f"0x{u.start:08x}", f"0x{u.end:08x}", u.kind) for u in units],
    )


def write_symbols(version_dir: Path, symbols: list[Symbol]) -> None:
    tsv.write(
        symbols_path(version_dir),
        SYMBOL_COLUMNS,
        [(s.name, f"0x{s.address:08x}", s.size, s.kind, s.unit) for s in symbols],
    )


def read_units(version_dir: Path) -> list[Unit]:
    return [
        Unit(r["path"], r["region"], int(r["start"], 16), int(r["end"], 16), r["kind"])
        for r in tsv.read(units_path(version_dir))
    ]


def read_symbols(version_dir: Path) -> list[Symbol]:
    return [
        Symbol(r["name"], int(r["address"], 16), int(r["size"]), r["kind"], r["unit"])
        for r in tsv.read(symbols_path(version_dir))
    ]
