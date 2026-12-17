"""A stand in compiler for the tests: it reads `fakecc:` lines of a source file and writes a relocatable object.

    fakecc.py [flags] -c SOURCE -o OUTPUT

Lines it reads, in the order they appear:

    // fakecc: func NAME WORD...           a global function in .text made of these words
    // fakecc: static NAME WORD...         a local function in .text
    // fakecc: section NAME HEXBYTES       bytes appended to a data section (.rodata, .data)
    // fakecc: object NAME SECTION OFFSET SIZE   a global datum in a data section
    // fakecc: reloc FUNC OFFSET TYPE SYMBOL     a relocation at FUNC + OFFSET; SYMBOL may be section:NAME
    // fakecc: fail MESSAGE                exit 1 with MESSAGE

-EL selects little endian words and -EB (the default) big endian. Every other flag is taken and ignored.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from synth import SHF_ALLOC, SHF_EXEC, SHF_WRITE, ElfSpec, Rel, Sec, Sym, build_elf, pack

TYPES = {"R_MIPS_32": 2, "R_MIPS_26": 4, "R_MIPS_HI16": 5, "R_MIPS_LO16": 6}


def main(argv: list[str]) -> int:
    little = "-EL" in argv
    source = Path(argv[argv.index("-c") + 1])
    output = Path(argv[argv.index("-o") + 1])
    text = bytearray()
    data: dict[str, bytearray] = {}
    symbols: list[Sym] = []
    starts: dict[str, int] = {}
    relocations: list[Rel] = []
    for line in source.read_text().splitlines():
        line = line.strip()
        if not line.startswith("// fakecc:"):
            continue
        words = line.split()[2:]
        kind = words[0]
        if kind == "fail":
            print(" ".join(words[1:]), file=sys.stderr)
            return 1
        if kind in ("func", "static"):
            name = words[1]
            body = pack([int(w, 16) for w in words[2:]], little)
            starts[name] = len(text)
            symbols.append(Sym(name, len(text), len(body), 1 if kind == "func" else 0, 2, ".text"))
            text += body
        elif kind == "section":
            data.setdefault(words[1], bytearray()).extend(bytes.fromhex(words[2]))
        elif kind == "object":
            symbols.append(Sym(words[1], int(words[3], 0), int(words[4], 0), 1, 1, words[2]))
        elif kind == "reloc":
            offset = starts[words[1]] + int(words[2], 0)
            relocations.append(Rel(".text", offset, TYPES[words[3]], words[4]))
    sections = [Sec(".text", flags=SHF_ALLOC | SHF_EXEC, data=bytes(text), align=16)]
    for name, body in data.items():
        flags = SHF_ALLOC | (0 if name == ".rodata" else SHF_WRITE)
        sections.append(Sec(name, flags=flags, data=bytes(body), align=8))
    names = {s.name for s in symbols}
    for rel in relocations:
        if not rel.symbol.startswith("section:") and rel.symbol not in names:
            symbols.append(Sym(rel.symbol, 0, 0, 1, 0, "UND"))
            names.add(rel.symbol)
    spec = ElfSpec(little=little, sections=sections, symbols=symbols, relocations=relocations, relocatable=True)
    output.write_bytes(build_elf(spec))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
