"""The ELF symbol table: every named symbol, and the FILE symbols that give the units in link order."""

from __future__ import annotations

from cakeunbake.dig.base import Absent, DigInput, Find, Found, Procedure, UnitEvidence, hex32
from cakeunbake.dig.language import language_of


class ElfSymtab:
    name = "elf_symtab"
    tag = "SYM"

    def read(self, given: DigInput) -> Found:
        program = given.program
        if program is None or program.elf is None:
            raise Absent("the program is no ELF")
        elf = program.elf
        symbols = elf.symbols()
        if not symbols:
            raise Absent("no symbol table")
        found = Found()
        rows: list[tuple[object, ...]] = []
        current: str | None = None
        members: dict[str, list[tuple[int, int, str]]] = {}
        order: list[str] = []
        for s in symbols:
            rows.append((s.table, s.index, s.name, s.section, hex32(s.value), s.size, s.bind, s.type))
            if not s.name:
                continue
            if s.type == "FILE":
                current = s.name
                if current not in members:
                    members[current] = []
                    order.append(current)
                found.finds.append(Find(s.name, "unit name", f"{s.table}[{s.index}]", "FILE symbol, link order"))
                continue
            if s.type not in ("FUNC", "OBJECT", "NOTYPE") or s.section in ("UND", "ABS"):
                continue
            found.finds.append(
                Find(
                    s.name,
                    "symbol",
                    f"{s.table}[{s.index}]",
                    f"{s.bind} {s.type} in {s.section}",
                    file_offset=elf.offset_of(s.value),
                    address=s.value,
                    length=s.size,
                )
            )
            section = elf.section(s.section)
            is_code = section is not None and section.code
            if is_code and s.type in ("FUNC", "NOTYPE"):
                found.procedures.append(Procedure(s.name, s.value, s.size, current or "", self.name))
            if current is not None:
                members[current].append((s.value, s.value + s.size, "code" if is_code else "data"))
        for path in order:
            spans = members[path]
            code = [(a, b) for a, b, kind in spans if kind == "code"]
            data = [x for x in spans if x[2] == "data"]
            found.units.append(
                UnitEvidence(
                    path=path,
                    evidence=self.name,
                    code_start=min(a for a, _ in code) if code else None,
                    code_end=max(b for _, b in code) if code else None,
                    procedures=len(code),
                    data_symbols=len(data),
                    language=language_of(path),
                )
            )
        found.tables["symtab"] = (("table", "index", "name", "section", "address", "size", "bind", "type"), rows)
        found.report.append(f"symbols {len(symbols)}, units {len(order)}, procedures {len(found.procedures)}")
        return found
