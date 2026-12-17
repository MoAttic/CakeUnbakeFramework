"""The tracked map of a version: `versions/<v>/units.tsv` and `versions/<v>/symbols.tsv`.

A unit is one source file of the original: a path, the region it sits in and its address range. A symbol is a
function or a datum with its address, size and unit. Both files are plain tables a person can read and edit, and
the recipes of Phase 2 rewrite them.

A tree may keep more columns than the framework reads (an object number, the name in the original binary, a
binding). Each unit and symbol carries those cells as they are, and a rewrite keeps every column in the order the
file already holds them.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from cakeunbake import tsv
from cakeunbake.project import ProjectError

UNIT_COLUMNS = ("path", "region", "start", "end", "kind")
SYMBOL_COLUMNS = ("name", "address", "size", "kind", "unit")
SOURCE_SUFFIXES = (".c", ".cpp", ".cc", ".cxx", ".s", ".S")
FUNCTION_COLUMNS = ("name", "address", "size", "unit", "state", "score", "source", "reason")
MEASURED_COLUMNS = ("name", "address", "size", "unit", "state", "score", "source")
"""The columns of `build/<v>/functions.tsv` that phase, report and the rename proof read, whoever built it."""

Extra = tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Unit:
    path: str
    region: str
    start: int
    end: int
    kind: str
    extra: Extra = ()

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
    extra: Extra = ()


def units_path(version_dir: Path) -> Path:
    return version_dir / "units.tsv"


def symbols_path(version_dir: Path) -> Path:
    return version_dir / "symbols.tsv"


def read_table(path: Path, required: Sequence[str]) -> tuple[list[str], list[dict[str, str]]]:
    """The columns and rows of a table, refused when its header lacks a column the framework reads."""
    columns = tsv.columns(path)
    missing = [c for c in required if c not in columns]
    if columns and missing:
        raise ProjectError(
            f"{path}: missing columns {', '.join(missing)}. "
            f"Add them to the header and every row: the table holds {', '.join(columns)}"
        )
    return columns, tsv.read(path)


def _extra(row: dict[str, str], columns: list[str], known: Sequence[str]) -> Extra:
    return tuple((c, row.get(c, "")) for c in columns if c not in known)


def _order(path: Path, known: Sequence[str], extras: Iterable[Extra]) -> list[str]:
    """The columns to write: the file's own order first, then every framework or extra column it lacks."""
    wanted = list(known)
    for extra in extras:
        wanted += [name for name, _ in extra if name not in wanted]
    present = [c for c in tsv.columns(path) if c in wanted]
    return present + [c for c in wanted if c not in present]


def write_units(version_dir: Path, units: list[Unit]) -> None:
    path = units_path(version_dir)
    tsv.write(
        path,
        _order(path, UNIT_COLUMNS, (u.extra for u in units)),
        [
            {
                **dict(u.extra),
                "path": u.path,
                "region": u.region,
                "start": f"0x{u.start:08x}",
                "end": f"0x{u.end:08x}",
                "kind": u.kind,
            }
            for u in units
        ],
    )


def write_symbols(version_dir: Path, symbols: list[Symbol]) -> None:
    path = symbols_path(version_dir)
    tsv.write(
        path,
        _order(path, SYMBOL_COLUMNS, (s.extra for s in symbols)),
        [
            {
                **dict(s.extra),
                "name": s.name,
                "address": f"0x{s.address:08x}",
                "size": s.size,
                "kind": s.kind,
                "unit": s.unit,
            }
            for s in symbols
        ],
    )


def read_units(version_dir: Path) -> list[Unit]:
    columns, rows = read_table(units_path(version_dir), UNIT_COLUMNS)
    return [
        Unit(
            r["path"], r["region"], int(r["start"], 16), int(r["end"], 16), r["kind"], _extra(r, columns, UNIT_COLUMNS)
        )
        for r in rows
    ]


def read_symbols(version_dir: Path) -> list[Symbol]:
    columns, rows = read_table(symbols_path(version_dir), SYMBOL_COLUMNS)
    return [
        Symbol(
            r["name"], int(r["address"], 16), int(r["size"]), r["kind"], r["unit"], _extra(r, columns, SYMBOL_COLUMNS)
        )
        for r in rows
    ]
