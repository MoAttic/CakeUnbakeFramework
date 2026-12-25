"""The map of a version read straight from its linked ELF and its link map.

A tree that links its own image names `[report] elf` and `[report] map` in `cakeunbake.toml` (a path with an optional
`{version}` in it). The report then takes units, symbols, judged functions and exact data tables from those two files
instead of from `versions/<v>/units.tsv`, `symbols.tsv`, `build/<v>/functions.tsv` and `data-exact.json`.

A function counts exact only because the whole rebuilt image hashes to the hash of record, so a differing image stops
the run. That hash does not prove packed code or data, which are exact only where their own bytes equal.
Nothing is guessed: a function that no object of the link map holds stops the run with its name.
"""

from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cakeunbake import tsv
from cakeunbake.binary.elf import Elf, ElfError
from cakeunbake.phase1.model import FUNCTION_COLUMNS, Symbol, Unit, write_symbols, write_units
from cakeunbake.plugin import ConsolePlugin
from cakeunbake.program import Program, Region
from cakeunbake.project import Project, ProjectError, Version

DATA_PREFIXES = (".data", ".rdata", ".rodata", ".sdata", ".srdata")
RUN_GAP = 15
FULL = re.compile(r"^ (\.\S+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+)\s*$")
NAME_ONLY = re.compile(r"^ (\.\S+)\s*$")
CONTINUED = re.compile(r"^\s{16,}0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+)\s*$")

Section = tuple[str, int, int, str]


@dataclass(frozen=True)
class Linked:
    """What one linked version holds, in the shapes the report reads."""

    units: list[Unit]
    symbols: list[Symbol]
    rows: list[dict[str, str]]
    data_exact: list[tuple[int, int]]
    verdict: dict[str, Any]


def read_map(path: Path) -> list[Section]:
    """The sized object file sections of a link map: (section, address, size, object)."""
    if not path.is_file():
        raise ProjectError(f"{path} is not there: link the version to write its map")
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    start = next((i for i, line in enumerate(lines) if line.startswith("Linker script and memory map")), None)
    if start is None:
        raise ProjectError(f"{path} has no memory map")
    out: list[Section] = []
    pending: str | None = None
    for line in lines[start:]:
        full = FULL.match(line)
        if full:
            out.append((full.group(1), int(full.group(2), 16), int(full.group(3), 16), full.group(4)))
            pending = None
            continue
        named = NAME_ONLY.match(line)
        if named:
            pending = named.group(1)
            continue
        cont = CONTINUED.match(line)
        if cont and pending:
            out.append((pending, int(cont.group(1), 16), int(cont.group(2), 16), cont.group(3)))
        pending = None
    return [s for s in out if s[3].endswith(".o") and s[2] > 0]


def runs(spans: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    """Spans that touch or lie within `gap` bytes of each other, joined."""
    out: list[list[int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


class _Owner:
    """The object whose sections hold an address."""

    def __init__(self, sections: list[tuple[int, int, str]], strip: str) -> None:
        self.sections = sorted(sections)
        self.starts = [s[0] for s in self.sections]
        self.strip = strip

    def of(self, address: int) -> str | None:
        i = bisect.bisect_right(self.starts, address) - 1
        if i >= 0 and self.sections[i][0] <= address < self.sections[i][1]:
            return _unit_name(self.sections[i][2], self.strip)
        return None


def _unit_name(obj: str, strip: str) -> str:
    name = obj.removeprefix(strip).removesuffix(".o")
    return name


def _region_of(regions: list[Region], address: int) -> Region | None:
    return next((r for r in regions if r.holds(address)), None)


def _loaded_bytes(elf: Elf, address: int, size: int) -> bytes:
    """The bytes the ELF loads at an address, or none when no one section holds them all."""
    for section in elf.sections:
        if section.loaded and not section.nobits and section.addr <= address <= section.addr + section.size - size:
            at = address - section.addr
            return elf.section_bytes(section)[at : at + size]
    return b""


def read_linked(project: Project, plugin: ConsolePlugin, version: Version, program: Program) -> Linked:
    paths = project.linked(version.name)
    if paths is None:
        raise ProjectError("the project names no linked ELF: set [report] elf and map in cakeunbake.toml")
    elf_path, map_path = paths
    image = project.build / version.name / plugin.image_name(version, program)
    if not image.is_file():
        raise ProjectError(f"{image} is not built: the report reads the linked version after its image is written")
    built = plugin.digest(image.read_bytes())
    expected = version.hash or plugin.digest(program.data)
    if built != expected:
        raise ProjectError(f"{image} does not hash to the hash of record: {built} is not {expected}")
    verdict = {
        "algorithm": plugin.hash_algorithm,
        "built": built,
        "expected": expected,
        "image": image.name,
        "match": True,
        "version": version.name,
    }
    packed = [p.region for p in program.packed]
    regions = [r for r in program.regions if not r.nobits] + packed
    strip = f"{project.build.relative_to(project.root).as_posix()}/{version.name}/"
    sections = [
        s for s in read_map(map_path) if not any(s[3].removeprefix(strip).startswith(p) for p in project.skip_objects)
    ]
    text = _Owner([(a, a + n, o) for name, a, n, o in sections if name.startswith(".text")], strip)
    data = _Owner([(a, a + n, o) for name, a, n, o in sections if name.startswith(DATA_PREFIXES)], strip)
    by_object: dict[tuple[str, str, str], list[tuple[int, int]]] = {}
    for name, a, n, o in sections:
        region = _region_of(regions, a)
        if region is None:
            continue
        kind = "code" if name.startswith(".text") else "data" if name.startswith(DATA_PREFIXES) else None
        if kind is None or (kind == "code") != region.code:
            continue
        by_object.setdefault((_unit_name(o, strip), region.name, kind), []).append((a, a + n))
    placed = [
        (path, region, f"0x{a:08x}", f"0x{b:08x}", kind, a)
        for (path, region, kind), spans in by_object.items()
        for a, b in runs(spans, RUN_GAP)
    ]
    placed.sort(key=lambda u: (u[5], u[0]))
    units = [Unit(path, region, int(start, 16), int(end, 16), kind) for path, region, start, end, kind, _ in placed]
    symbols: list[Symbol] = []
    rows: list[dict[str, str]] = []
    try:
        elf = Elf.read(str(elf_path))
    except (ElfError, OSError) as error:
        raise ProjectError(f"{elf_path} is not a readable ELF: {error}") from error
    for sym in elf.symbols():
        if sym.table != ".symtab" or sym.type not in ("FUNC", "OBJECT", "NOTYPE") or sym.size == 0:
            continue
        if sym.shndx == 0 or sym.shndx >= len(elf.sections):
            continue
        section = elf.sections[sym.shndx]
        if not section.loaded or section.nobits:
            continue
        region = _region_of(regions, sym.value)
        if region is None:
            continue
        if section.code:
            if not region.code:
                continue
            unit = text.of(sym.value)
            if unit is None:
                raise ProjectError(f"function {sym.name} at 0x{sym.value:08x} is in no object of {map_path}")
            source = unit if (project.root / unit).is_file() else ""
            # The image hash does not prove packed code, as the image holds it compressed: compare the bytes themselves.
            proven = region not in packed or _loaded_bytes(elf, sym.value, sym.size) == program.read(
                sym.value, sym.size
            )
            symbols.append(Symbol(sym.name, sym.value, sym.size, "func", unit))
            rows.append(
                {
                    "name": sym.name,
                    "address": f"0x{sym.value:08x}",
                    "size": str(sym.size),
                    "unit": unit,
                    "state": "exact" if proven else "unmatched",
                    "score": "1.0" if proven else "0.0",
                    "source": source,
                    "reason": "",
                }
            )
        elif not region.code:
            unit = data.of(sym.value)
            if unit is not None:
                symbols.append(Symbol(sym.name, sym.value, sym.size, "data", unit))
    symbols.sort(key=lambda s: (s.address, s.name))
    rows.sort(key=lambda r: (int(r["address"], 16), r["name"]))
    exact: list[tuple[int, int]] = []
    for name, a, n, _o in sections:
        region = _region_of(regions, a)
        if region is None or region.code or not name.startswith(DATA_PREFIXES):
            continue
        end = min(a + n, region.end)
        # The image hash does not prove packed data, as the image holds it compressed: compare the bytes themselves.
        if region in packed and _loaded_bytes(elf, a, end - a) != program.read(a, end - a):
            continue
        exact.append((a, end))
    return Linked(units, symbols, rows, runs(exact, 0), verdict)


def write_linked(project: Project, version: Version, linked: Linked) -> list[str]:
    """Write the tracked map and what the build measured, as the report reads them without the ELF."""
    folder = project.version_dir(version.name)
    build = project.build / version.name
    write_units(folder, linked.units)
    write_symbols(folder, linked.symbols)
    tsv.write(build / "functions.tsv", FUNCTION_COLUMNS, [[r[c] for c in FUNCTION_COLUMNS] for r in linked.rows])
    (build / "data-exact.json").write_text(json.dumps([list(x) for x in linked.data_exact]) + "\n", encoding="utf-8")
    (build / "verify.json").write_text(json.dumps(linked.verdict, sort_keys=True) + "\n", encoding="utf-8")
    exact_bytes = sum(b - a for a, b in linked.data_exact)
    return [
        f"linked {version.name}: {len(linked.units)} units, {len(linked.symbols)} symbols, "
        f"{len(linked.rows)} functions, {exact_bytes} exact data bytes"
    ]
