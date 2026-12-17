"""The header of the program: the facts the plugin read, its regions, its sections and the container files."""

from __future__ import annotations

from cakeunbake.dig.base import Absent, DigInput, Find, Found


class Header:
    name = "header"
    tag = "HDR"

    def read(self, given: DigInput) -> Found:
        program = given.program
        if program is None:
            raise Absent("no program given")
        found = Found()
        found.report.append(f"program {program.name}, {len(program.data)} bytes, entry 0x{program.entry:08x}")
        for key, value in program.facts:
            found.finds.append(Find(value, "header", "program header", key))
            found.report.append(f"  {key}: {value}")
        for region in program.regions:
            kind = "code" if region.code else ("zeroed" if region.nobits else "data")
            found.finds.append(
                Find(
                    region.name,
                    "region",
                    "plugin unpack",
                    f"{kind} region of {region.size} bytes",
                    file_offset=None if region.nobits else region.offset,
                    address=region.vaddr,
                    length=region.size,
                )
            )
            found.report.append(f"  region {region.name} {kind} 0x{region.vaddr:08x} size {region.size}")
        elf = program.elf
        if elf is not None:
            for section in elf.sections[1:]:
                found.finds.append(
                    Find(
                        section.name,
                        "section",
                        f"section header {section.index}",
                        f"{section.type_name} flags 0x{section.flags:x} align {section.addralign}",
                        file_offset=section.offset,
                        address=section.addr,
                        length=section.size,
                    )
                )
            debug = [s.name for s in elf.sections if s.name.startswith((".debug", ".mdebug", ".stab", ".line"))]
            found.report.append(f"  debug sections: {', '.join(debug) if debug else 'none'}")
            comment = elf.section(".comment")
            if comment is not None:
                parts = sorted({p.decode("latin-1") for p in elf.section_bytes(comment).split(b"\0") if p.strip()})
                for text in parts:
                    found.finds.append(Find(text, "version", ".comment", "compiler identification"))
        for path, size, digest in program.container:
            found.finds.append(Find(path, "container file", "container directory", f"sha256 {digest}", length=size))
        return found
