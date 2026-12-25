"""The assembly dependency rules: which extracted files each object assembles.

The compiler's assembly for a unit holds only an `.include` line for each extracted file its INCLUDE_ASM,
INCLUDE_RODATA and INCLUDE_DATA lines name: the assembler reads the file's content, so an edit in place (a symbol
renamed by hand or by a tool, with the preprocessed text unchanged and the compile answered by the cache) is an input
of the object that no other rule lists.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

INCLUDE_LINE = re.compile(rb'INCLUDE_(ASM|RODATA|DATA)\(\s*"(\w+)"\s*,\s*(\w+)\s*[,)]')
RULES_NAME = "asm.deps"
LONG_AGO = 1_000_000_000
"""The date that makes make build an output again."""


def _named_files(source: str, asm_root: str, version: str) -> list[str]:
    """The extracted files of one version that the lines of a source name and that exist."""
    files = []
    for kind, segment, symbol in sorted(set(INCLUDE_LINE.findall(Path(source).read_bytes()))):
        folder = "nonmatchings" if kind == b"ASM" else "data"
        files.append(f"{asm_root}/{version}/{folder}/{segment.decode()}/{symbol.decode()}.s")
    return [path for path in files if os.path.exists(path)]


def asm_deps(asm_root: str, build: str, sources: list[str], out: str, versions: list[str]) -> int:
    """Write the make rules that tie each object to the extracted files its source names. Returns the rule count."""
    walked = sorted(w for top in sources for w in os.walk(top))
    paths = [os.path.join(here, name) for here, _, names in walked for name in sorted(names)]
    rules = [
        f"{build}/{version}/{path}.o: {' '.join(files)}\n"
        for path in paths
        for version in versions
        if (files := _named_files(path, asm_root, version))
    ]
    tmp = f"{out}.{os.getpid()}"
    Path(tmp).write_text("".join(rules), encoding="utf-8")
    os.replace(tmp, out)
    return len(rules)


def rules_text(build: str) -> str:
    """The rules file of a build folder, empty before the first `asm-deps`."""
    path = Path(build) / RULES_NAME
    return path.read_text(encoding="utf-8") if path.exists() else ""


def parse_rules(text: str) -> dict[str, list[str]]:
    """Each object of a rules file and the files it assembles."""
    return {target: named.split() for target, _, named in (line.partition(": ") for line in text.splitlines())}
