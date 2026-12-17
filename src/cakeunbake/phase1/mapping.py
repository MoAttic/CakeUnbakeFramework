"""The map command: every function boundary and every source file of a version, into units.tsv and symbols.tsv.

Names and bounds come first from the dig (procedures with their sizes, the units of table two) and from the
program's own symbol table. The code those leave unnamed is scanned for MIPS function bounds, and each function
found that way takes a `func_` placeholder name that the guardrails count until a recipe names it. Code no source
file claims becomes an `unmapped/` unit, so the map always covers every byte of every code region.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from cakeunbake import tsv
from cakeunbake.binary.mips import function_bounds
from cakeunbake.phase1.model import Symbol, Unit, write_symbols, write_units
from cakeunbake.plugin import Plugin, c_identifier
from cakeunbake.program import Program, Region


@dataclass(frozen=True)
class MapReport:
    version: str
    functions: int
    named: int
    placeholders: int
    units: int
    unmapped: int
    data_symbols: int

    def lines(self) -> list[str]:
        return [
            f"map {self.version}: {self.functions} functions, {self.named} named, {self.placeholders} placeholders",
            f"map {self.version}: {self.units} units, {self.unmapped} unmapped, {self.data_symbols} data symbols",
        ]


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "", name) or "region"


def _clean_path(plugin: Plugin, path: str) -> str:
    """The path a unit takes under the source root: SDK units under their library folder, and the original
    folders otherwise, without a leading `src/` that the source root already stands for."""
    clean = path.replace("\\", "/")
    while clean.startswith(("./", "../", "/")):
        clean = clean.split("/", 1)[1]
    clean = clean.removeprefix("src/")
    return plugin.library_of_path(path) or clean


def _known(program: Program, dig: Path | None) -> tuple[dict[int, tuple[str, int]], dict[int, str], list[Unit]]:
    """Named functions (address to name and size), named data and the units of table two."""
    functions: dict[int, tuple[str, int]] = {}
    data: dict[int, str] = {}
    units: list[Unit] = []
    if program.elf is not None:
        for s in program.elf.symbols():
            if not s.name or s.section in ("UND", "ABS") or s.type in ("FILE", "SECTION"):
                continue
            region = program.region_at(s.value)
            if region is None:
                continue
            if region.code and s.type in ("FUNC", "NOTYPE"):
                if s.value not in functions or (s.size and not functions[s.value][1]):
                    functions[s.value] = (s.name, s.size)
            elif not region.code:
                data.setdefault(s.value, s.name)
    if dig is not None:
        for row in tsv.read(dig / "procedures.tsv"):
            address, size = int(row["address"], 16), int(row["size"] or 0)
            have = functions.get(address)
            if have is None or (size and not have[1]):
                functions[address] = (row["name"], size)
        for row in tsv.read(dig / "table1-finds.tsv"):
            if row["kind"] == "data symbol" and row["address"]:
                data.setdefault(int(row["address"], 16), row["name"])
        for row in tsv.read(dig / "table2-files.tsv"):
            if row["state"] != "confirmed":
                continue
            start, end = int(row["code_start"], 16), int(row["code_end"], 16)
            region = program.region_at(start)
            if region is not None and region.code and end > start:
                units.append(Unit(row["path"], region.name, start, min(end, region.end), "code"))
    return functions, data, units


def _bounds(program: Program, region: Region, functions: dict[int, tuple[str, int]]) -> list[tuple[int, int]]:
    """Sized functions stand as given. The rest of the region is scanned, with every named start kept."""
    sized = sorted((a, a + size) for a, (_, size) in functions.items() if size and region.holds(a))
    kept: list[tuple[int, int]] = []
    for a, b in sized:
        if not kept or a >= kept[-1][1]:
            kept.append((a, min(b, region.end)))
    out = list(kept)
    cursor = region.vaddr
    for a, b in [*kept, (region.end, region.end)]:
        if a > cursor:
            data = program.read(cursor, a - cursor)
            starts = [s for s in functions if cursor <= s < a]
            out.extend((x.start, x.end) for x in function_bounds(data, cursor, program.little, starts))
        cursor = max(cursor, b)
    return sorted(out)


def map_version(plugin: Plugin, program: Program, version: str, version_dir: Path, dig: Path | None) -> MapReport:
    functions, data, dig_units = _known(program, dig)
    symbols: list[Symbol] = []
    units: list[Unit] = []
    taken: set[str] = set()
    for region in program.code_regions():
        claimed = sorted((u for u in dig_units if u.region == region.name), key=lambda u: (u.start, u.path))
        cursor = region.vaddr
        mine: list[Unit] = []
        for unit in [*claimed, Unit("", region.name, region.end, region.end, "code")]:
            if unit.start < cursor:
                continue
            if unit.start > cursor:
                gap = program.read(cursor, unit.start - cursor)
                if mine and not any(gap):
                    last = mine.pop()
                    mine.append(Unit(last.path, last.region, last.start, unit.start, last.kind))
                else:
                    mine.append(
                        Unit(f"unmapped/{_slug(region.name)}_{cursor:08X}.s", region.name, cursor, unit.start, "code")
                    )
            if unit.path:
                mine.append(Unit(_clean_path(plugin, unit.path), region.name, unit.start, unit.end, "code"))
                cursor = unit.end
        units.extend(mine)
        for a, b in _bounds(program, region, functions):
            name = functions.get(a, ("", 0))[0]
            if not name or not c_identifier(name) or name in taken:
                name = f"func_{a:08X}"
            taken.add(name)
            owner = next((u.path for u in units if u.region == region.name and u.holds(a)), "")
            symbols.append(Symbol(name, a, b - a, "func", owner))
    for region in program.regions:
        if region.code or region.nobits:
            continue
        path = f"data/{_slug(region.name)}.s"
        units.append(Unit(path, region.name, region.vaddr, region.end, "data"))
        points = sorted(a for a in data if region.holds(a))
        for k, a in enumerate(points):
            end = points[k + 1] if k + 1 < len(points) else region.end
            name = data[a] if c_identifier(data[a]) and data[a] not in taken else f"D_{a:08X}"
            taken.add(name)
            symbols.append(Symbol(name, a, end - a, "data", path))
    symbols.sort(key=lambda s: (s.address, s.name))
    version_dir.mkdir(parents=True, exist_ok=True)
    write_units(version_dir, units)
    write_symbols(version_dir, symbols)
    funcs = [s for s in symbols if s.kind == "func"]
    placeholders = sum(1 for s in funcs if s.name.startswith("func_"))
    return MapReport(
        version=version,
        functions=len(funcs),
        named=len(funcs) - placeholders,
        placeholders=placeholders,
        units=len(units),
        unmapped=sum(1 for u in units if u.path.startswith("unmapped/")),
        data_symbols=sum(1 for s in symbols if s.kind == "data"),
    )
