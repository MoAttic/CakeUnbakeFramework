"""The dig command: run every reader, then write table one (every find) and table two (every source file).

table1-finds.tsv holds one row per find with an id made of the reader tag and the row number. table2-files.tsv
holds one row per original source file, merged across the readers that name it. A second run on the same input
writes the same bytes.
"""

from __future__ import annotations

import os
from pathlib import Path

from cakeunbake import tsv
from cakeunbake.dig.base import (
    FIND_COLUMNS,
    UNIT_COLUMNS,
    Absent,
    DigInput,
    Found,
    Procedure,
    Reader,
    UnitEvidence,
    hex32,
    hexoff,
)
from cakeunbake.dig.header import Header
from cakeunbake.dig.language import language_of
from cakeunbake.dig.mdebug import Mdebug
from cakeunbake.dig.psyq import PsyqLnk, PsyqSym
from cakeunbake.dig.stabs import Stabs
from cakeunbake.dig.strings import Strings
from cakeunbake.dig.symtab import ElfSymtab

CORE_READERS: tuple[type[Reader], ...] = (Header, ElfSymtab, Mdebug, Stabs, PsyqSym, PsyqLnk, Strings)
PRIORITY = ("mdebug", "elf_symtab", "psyq_sym", "stabs", "psyq_lnk", "strings")
PROCEDURES_FILE = "procedures.tsv"
PROCEDURE_COLUMNS = ("name", "address", "size", "unit", "evidence")


def readers(given: DigInput) -> list[Reader]:
    return [cls() for cls in CORE_READERS] + given.plugin.readers()


def _norm(path: str) -> str:
    clean = path.replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    return clean


def merge_units(found: dict[str, Found]) -> list[UnitEvidence]:
    """One row per source path. The reader first in PRIORITY with a code range gives the range."""
    by_path: dict[str, list[UnitEvidence]] = {}

    def key_of(path: str) -> str:
        """The path already in the table that names the same file: the same path, or one file of that name."""
        clean = _norm(path)
        if clean in by_path:
            return clean
        base = os.path.basename(clean)
        same = [p for p in by_path if os.path.basename(p) == base]
        return same[0] if len(same) == 1 else clean

    for reader in PRIORITY:
        if reader not in found:
            continue
        for unit in found[reader].units:
            by_path.setdefault(key_of(unit.path), []).append(unit)
    if "strings" in found:
        for find in found["strings"].finds:
            if find.kind in ("assert path", "source path", "source file"):
                key = key_of(find.name)
                by_path.setdefault(key, []).append(
                    UnitEvidence(path=key, evidence="strings", language=language_of(key))
                )
    merged: list[UnitEvidence] = []
    for path, units in by_path.items():
        ranged = [u for u in units if u.code_start is not None]
        best = ranged[0] if ranged else units[0]
        evidence = ",".join(dict.fromkeys(u.evidence for u in units))
        merged.append(
            UnitEvidence(
                path=path,
                evidence=evidence,
                code_start=best.code_start,
                code_end=best.code_end if best.code_end is not None else None,
                procedures=best.procedures,
                data_symbols=best.data_symbols,
                language=best.language or language_of(path),
            )
        )
    confirmed = sorted((u for u in merged if u.code_start is not None), key=lambda u: (u.code_start or 0, u.path))
    opened = sorted((u for u in merged if u.code_start is None), key=lambda u: u.path)
    return confirmed + opened


def merge_procedures(found: dict[str, Found]) -> list[Procedure]:
    """One row per procedure address. A sized record wins over an unsized one, then PRIORITY order."""
    best: dict[int, Procedure] = {}
    for reader in PRIORITY:
        if reader not in found:
            continue
        for proc in found[reader].procedures:
            have = best.get(proc.address)
            if have is None or (not have.size and proc.size):
                best[proc.address] = proc
    return [best[a] for a in sorted(best)]


def dig(given: DigInput, out: Path) -> list[str]:
    """Run the dig and write its files into `out`. Returns the report, one line per step."""
    out.mkdir(parents=True, exist_ok=True)
    report: list[str] = []
    found: dict[str, Found] = {}
    rows: list[tuple[object, ...]] = []
    for reader in readers(given):
        try:
            result = reader.read(given)
        except Absent as why:
            report.append(f"{reader.name}: skipped, {why}")
            continue
        found[reader.name] = result
        report.append(f"{reader.name}: " + ("; ".join(result.report) if result.report else "read"))
        for name, (columns, table) in sorted(result.tables.items()):
            tsv.write(out / f"{name}.tsv", columns, table)
        for find in result.finds:
            rows.append(
                (
                    f"{reader.tag}-{len(rows):06d}",
                    find.name,
                    find.kind,
                    hexoff(find.file_offset),
                    hex32(find.address),
                    "" if find.length is None else find.length,
                    find.source,
                    find.meaning,
                    find.state,
                )
            )
    tsv.write(out / "table1-finds.tsv", FIND_COLUMNS, rows)
    units = merge_units(found)
    tsv.write(
        out / "table2-files.tsv",
        UNIT_COLUMNS,
        [
            (
                i,
                u.path,
                hex32(u.code_start),
                hex32(u.code_end),
                (u.code_end - u.code_start) if u.code_start is not None and u.code_end is not None else "",
                u.procedures,
                u.data_symbols,
                u.language,
                u.evidence,
                u.state,
            )
            for i, u in enumerate(units)
        ],
    )
    procedures = merge_procedures(found)
    tsv.write(
        out / PROCEDURES_FILE,
        PROCEDURE_COLUMNS,
        [(p.name, hex32(p.address), p.size, p.unit, p.evidence) for p in procedures],
    )
    confirmed = sum(1 for u in units if u.state == "confirmed")
    report.append(f"table one rows {len(rows)}")
    report.append(f"table two rows {len(units)}, confirmed {confirmed}, open {len(units) - confirmed}")
    report.append(f"procedures {len(procedures)}")
    (out / "dig.log").write_text("\n".join(report) + "\n", encoding="utf-8")
    return report
