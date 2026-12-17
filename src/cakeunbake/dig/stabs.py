"""The `.stab` records: source units (N_SO, N_SOL) and functions (N_FUN) of a stabs debug program."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from cakeunbake.binary.elf import cstring
from cakeunbake.dig.base import Absent, DigInput, Find, Found, Procedure, UnitEvidence, hex32
from cakeunbake.dig.language import language_of

N_UNDF = 0x00
N_FUN = 0x24
N_SO = 0x64
N_SOL = 0x84
NAMES = {0x00: "N_UNDF", 0x20: "N_GSYM", 0x24: "N_FUN", 0x26: "N_STSYM", 0x28: "N_LCSYM", 0x44: "N_SLINE"}
NAMES |= {0x64: "N_SO", 0x80: "N_LSYM", 0x84: "N_SOL", 0xA0: "N_PSYM", 0xC0: "N_LBRAC", 0xE0: "N_RBRAC"}


@dataclass
class _Unit:
    path: str
    start: int
    end: int | None = None
    functions: list[tuple[str, int]] = field(default_factory=list)


class Stabs:
    name = "stabs"
    tag = "STB"

    def read(self, given: DigInput) -> Found:
        program = given.program
        if program is None or program.elf is None:
            raise Absent("the program is no ELF")
        elf = program.elf
        stab, strings = elf.section(".stab"), elf.section(".stabstr")
        if stab is None or strings is None:
            raise Absent("no .stab section")
        found = Found()
        rows: list[tuple[object, ...]] = []
        base = next_base = 0
        units: list[_Unit] = []
        current: _Unit | None = None
        for i in range(stab.size // 12):
            strx, kind, other, desc, value = struct.unpack_from(elf.end + "IBBHI", elf.data, stab.offset + i * 12)
            if kind == N_UNDF:
                base, next_base = next_base, next_base + value
                continue
            text = cstring(elf.data, strings.offset + base + strx) if base + strx < strings.size else ""
            rows.append((i, NAMES.get(kind, f"0x{kind:02x}"), other, desc, hex32(value), text))
            if kind == N_SO:
                if not text:
                    if current is not None and value:
                        current.end = value
                    current = None
                elif not text.endswith("/"):
                    current = _Unit(text, value)
                    units.append(current)
                    found.finds.append(Find(text, "unit name", f"stab {i} N_SO", "source unit", address=value))
            elif kind == N_SOL and text:
                found.finds.append(Find(text, "included source", f"stab {i} N_SOL", "source switched to inside a unit"))
            elif kind == N_FUN and text and current is not None:
                name = text.split(":", 1)[0]
                current.functions.append((name, value))
                found.finds.append(
                    Find(
                        name,
                        "procedure",
                        f"stab {i} N_FUN",
                        f"function of {current.path}",
                        file_offset=elf.offset_of(value),
                        address=value,
                    )
                )
        ordered = sorted(units, key=lambda u: u.start)
        for k, unit in enumerate(ordered):
            end = unit.end if unit.end is not None else (ordered[k + 1].start if k + 1 < len(ordered) else None)
            starts = sorted(v for _, v in unit.functions)
            for name, value in unit.functions:
                later = [s for s in [*starts, *([end] if end is not None else [])] if s > value]
                found.procedures.append(Procedure(name, value, later[0] - value if later else 0, unit.path, "stabs"))
            found.units.append(
                UnitEvidence(
                    path=unit.path,
                    evidence="stabs",
                    code_start=unit.start if unit.functions else None,
                    code_end=end if unit.functions else None,
                    procedures=len(unit.functions),
                    language=language_of(unit.path),
                )
            )
        found.tables["stabs"] = (("index", "type", "other", "desc", "value", "string"), rows)
        found.report.append(f"stabs {len(rows)}, units {len(units)}")
        return found
