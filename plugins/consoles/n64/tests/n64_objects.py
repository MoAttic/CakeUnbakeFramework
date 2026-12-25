"""Small objects and stand in tools that the pass tests share."""

from __future__ import annotations

import stat
import struct
import sys
from pathlib import Path

import synth

from cakeunbake.binary.elf import Elf, Section

OLD = 10**18
A, X = synth.SHF_ALLOC, synth.SHF_EXEC
SYMBOLS = """big = 0x80000100; // size:0x20 segment:main
inner = 0x80000110; // size:4 segment:main
apart = 0x80000110; // size:4 segment:other
past = 0x80000120; // size:4 segment:main
skipped = 0x80000118; // ignore:true segment:main
fixed = 0x80000118; // absolute:true segment:main

"""


def tool(path: Path, body: str) -> str:
    """A small executable script that stands in for an external tool."""
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def obj(
    text_size: int = 16,
    *,
    name: str = ".text",
    words: list[int] | None = None,
    symbols: list[synth.Sym] | None = None,
    relocations: list[synth.Rel] | None = None,
    extra: list[synth.Sec] | None = None,
) -> bytes:
    body = struct.pack(">" + "I" * (text_size // 4), *(words or [0x24020000 + i for i in range(text_size // 4)]))
    return synth.build_elf(
        synth.ElfSpec(
            little=False,
            relocatable=True,
            sections=[synth.Sec(name, flags=A | X, data=body), *(extra or [])],
            symbols=symbols if symbols is not None else [synth.Sym("fn", 0, text_size, 1, 2, name)],
            relocations=relocations or [],
        )
    )


def section_of(raw: bytes, name: str) -> Section:
    found = Elf.parse(raw).section(name)
    assert found is not None, name
    return found
