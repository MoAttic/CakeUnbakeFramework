"""Place the functions of one relocatable object at the addresses the map gives them.

Each function of the object lands at the address of the symbol of the same name. A reference to a named symbol
resolves through the map. A reference through a section symbol resolves when that section's base is known: a code
section whose functions all keep their offsets, or a data section whose base the original program's own
instructions give at every reference site. A data section placed so is compared with the original bytes too. A
reference that resolves nowhere is named, and the function that holds it cannot count exact.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from cakeunbake.binary.elf import SHT_NOBITS, SHT_PROGBITS, Elf, Relocation, Section
from cakeunbake.binary.elf import Symbol as ElfSymbol
from cakeunbake.binary.mips import (
    R_MIPS_26,
    R_MIPS_32,
    R_MIPS_HI16,
    R_MIPS_LO16,
    Fixup,
    RelocationError,
    apply_relocations,
)
from cakeunbake.program import Program


@dataclass
class Placed:
    name: str
    address: int
    data: bytes
    relocated: dict[int, int] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)


@dataclass
class Linked:
    functions: dict[str, Placed] = field(default_factory=dict)
    data_exact: list[tuple[int, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _signed16(value: int) -> int:
    return value - 0x10000 if value & 0x8000 else value


def _word(data: bytes, offset: int, little: bool) -> int:
    value: int = struct.unpack_from("<I" if little else ">I", data, offset)[0]
    return value


def _function_spans(obj: Elf, symbols: list[ElfSymbol], section: Section) -> list[tuple[ElfSymbol, int, int]]:
    funcs = sorted(
        (
            s
            for s in symbols
            if s.shndx == section.index and s.name and (s.type == "FUNC" or (s.type == "NOTYPE" and s.bind != "LOCAL"))
        ),
        key=lambda s: s.value,
    )
    out = []
    for k, sym in enumerate(funcs):
        end = sym.value + sym.size if sym.size else (funcs[k + 1].value if k + 1 < len(funcs) else section.size)
        out.append((sym, sym.value, end))
    return out


def _data_bases(
    obj: Elf,
    symbols: list[ElfSymbol],
    spans: dict[int, list[tuple[ElfSymbol, int, int]]],
    by_name: dict[str, int],
    placed_at: dict[str, int],
    program: Program,
) -> dict[int, int]:
    """The base of each data section, from its named symbols or from the original words at every reference."""
    candidates: dict[int, set[int]] = {}
    for sym in symbols:
        if sym.type == "OBJECT" and sym.name in by_name and sym.shndx < len(obj.sections):
            candidates.setdefault(sym.shndx, set()).add(by_name[sym.name] - sym.value)
    for index, entries in spans.items():
        section = obj.sections[index]
        relocs = obj.relocations(section)
        for sym, start, end in entries:
            if sym.name not in placed_at:
                continue
            base = placed_at[sym.name] - start
            pending: list[Relocation] = []
            for rel in relocs:
                if not start <= rel.offset < end:
                    continue
                target = symbols[rel.symbol]
                if target.type != "SECTION" or obj.sections[target.shndx].code:
                    continue
                original = program.read(base + rel.offset, 4)
                mine = _word(obj.data, section.offset + rel.offset, obj.little)
                theirs = _word(original, 0, program.little)
                if rel.type == R_MIPS_HI16:
                    pending.append(rel)
                elif rel.type == R_MIPS_LO16:
                    for hi in pending:
                        hi_mine = _word(obj.data, section.offset + hi.offset, obj.little)
                        hi_theirs = _word(program.read(base + hi.offset, 4), 0, program.little)
                        addend = ((hi_mine & 0xFFFF) << 16) + _signed16(mine & 0xFFFF)
                        value = ((hi_theirs & 0xFFFF) << 16) + _signed16(theirs & 0xFFFF)
                        candidates.setdefault(target.shndx, set()).add((value - addend) & 0xFFFFFFFF)
                    pending = []
                elif rel.type == R_MIPS_32:
                    candidates.setdefault(target.shndx, set()).add((theirs - mine) & 0xFFFFFFFF)
    return {index: next(iter(values)) for index, values in candidates.items() if len(values) == 1}


def link_object(obj: Elf, by_name: dict[str, int], program: Program) -> Linked:
    result = Linked()
    symbols = obj.symbols()
    code = [s for s in obj.sections if s.code and s.type == SHT_PROGBITS]
    spans = {s.index: _function_spans(obj, symbols, s) for s in code}
    placed_at = {
        sym.name: by_name[sym.name] for entries in spans.values() for sym, _, _ in entries if sym.name in by_name
    }
    bases: dict[int, int] = {}
    for index, entries in spans.items():
        offsets = {by_name[sym.name] - start for sym, start, _ in entries if sym.name in by_name}
        if len(offsets) == 1:
            bases[index] = next(iter(offsets))
    bases.update(_data_bases(obj, symbols, spans, by_name, placed_at, program))

    def resolve(sym: ElfSymbol) -> int | None:
        if sym.type == "SECTION":
            return bases.get(sym.shndx)
        if sym.name in by_name and (sym.bind != "LOCAL" or sym.shndx in bases or sym.shndx == 0):
            return by_name[sym.name]
        if 0 < sym.shndx < len(obj.sections) and sym.shndx in bases:
            return bases[sym.shndx] + sym.value
        return by_name.get(sym.name)

    for index, entries in spans.items():
        section = obj.sections[index]
        raw = obj.section_bytes(section)
        relocs = obj.relocations(section)
        for sym, start, end in entries:
            if sym.name not in by_name:
                result.notes.append(f"{sym.name} is defined by the object and named nowhere in the map")
                continue
            body = bytearray(raw[start:end])
            fixups: list[Fixup] = []
            placed = Placed(sym.name, by_name[sym.name], b"")
            for rel in relocs:
                if not start <= rel.offset < end:
                    continue
                target_sym = symbols[rel.symbol]
                target = resolve(target_sym)
                placed.relocated[rel.offset - start] = rel.type
                if target is None:
                    label = target_sym.name or f"section {obj.sections[target_sym.shndx].name}"
                    if label not in placed.unresolved:
                        placed.unresolved.append(label)
                    continue
                fixups.append(Fixup(rel.offset - start, rel.type, target, rel.addend))
            try:
                apply_relocations(body, fixups, obj.little)
            except RelocationError as error:
                placed.unresolved.append(str(error))
            placed.data = bytes(body)
            result.functions[sym.name] = placed
    for section in obj.sections:
        if section.code or section.index not in bases or section.type not in (SHT_PROGBITS, SHT_NOBITS):
            continue
        if section.type == SHT_NOBITS or not section.size:
            continue
        base = bases[section.index]
        body = bytearray(obj.section_bytes(section))
        fixups = []
        complete = True
        for rel in obj.relocations(section):
            target = resolve(symbols[rel.symbol])
            if target is None or rel.type not in (R_MIPS_32, R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16):
                complete = False
                continue
            fixups.append(Fixup(rel.offset, rel.type, target, rel.addend))
        try:
            apply_relocations(body, fixups, obj.little)
            original = program.read(base, len(body))
        except (RelocationError, ValueError):
            complete = False
            original = b""
        if complete and bytes(body) == original:
            result.data_exact.append((base, base + len(body)))
        else:
            result.notes.append(f"data section {section.name} at 0x{base:08x} differs from the original")
    return result
