"""The strings of the program, classed by their text alone.

A string is a printable run of four or more bytes that ends in a zero byte. The classes that name something become
finds: source paths and file names, assert paths with their line, printf labels (the function name a diagnostic
starts with), format strings, version and compiler strings, and asset names.
"""

from __future__ import annotations

import re
from collections import Counter

from cakeunbake.dig.base import Absent, DigInput, Find, Found, hex32, hexoff
from cakeunbake.language import for_path, suffixes
from cakeunbake.tsv import escape

PRINTF_LABEL = re.compile(r"^\s*\[?(?P<label>[A-Za-z_][A-Za-z0-9_:]{2,})(?:\(\))?\]?\s*[:>-]\s")
FORMAT = re.compile(r"%[-+ 0#]*(\d+|\*)?(\.\d+)?[hlLqjzt]*[diouxXeEfgGcspn]")
VERSION = re.compile(
    r"(Version|Ver\.|\bv\d+\.\d|Copyright|\(C\)|GNU|\bgcc\b|GCC|Metrowerks|CodeWarrior|SN Systems|ProDG|"
    r"Psy-Q|PsyQ|libultra|Nintendo|Sony Computer|\bSCE\b|Compiled|Built)"
)
ASSET = re.compile(r"^[\w./\\:-]+\.([A-Za-z0-9]{2,4})$")
PRINTABLE = frozenset(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}
MEANING = {
    "source path": "source path kept in the program text",
    "source file": "source file name kept in the program text",
    "assert path": "assert or diagnostic text that names a source file and line",
    "printf label": "the function or module name a diagnostic print starts with",
    "format": "format string of a print or scan call",
    "version": "version, compiler or copyright string",
    "asset name": "name of a file or asset the program opens",
}


def assert_path() -> re.Pattern[str]:
    """A source path of any installed language followed by a line number."""
    names = "|".join(re.escape(suffix) for suffix in suffixes())
    return re.compile(rf"(?P<path>[\w./\\-]+(?:{names}))\b[\"']?[:(, ]+(?:line\s*)?(?P<line>\d+)", re.I)


def classify(text: str) -> str:
    stripped = text.strip()
    if for_path(stripped) and " " not in stripped:
        return "source path" if ("/" in stripped or "\\" in stripped) else "source file"
    if assert_path().search(text):
        return "assert path"
    if PRINTF_LABEL.match(text) and (FORMAT.search(text) or text.rstrip().endswith(("\n", "!", "."))):
        return "printf label"
    if VERSION.search(text):
        return "version"
    if FORMAT.search(text):
        return "format"
    if ASSET.match(stripped) and len(stripped) <= 64:
        return "asset name"
    return "text"


def runs(buf: bytes, minimum: int = 4) -> list[tuple[int, str]]:
    out = []
    i, n = 0, len(buf)
    while i < n:
        if buf[i] in PRINTABLE:
            j = i
            while j < n and buf[j] in PRINTABLE:
                j += 1
            if j < n and buf[j] == 0 and j - i >= minimum:
                out.append((i, buf[i:j].decode("latin-1")))
            i = j + 1
        else:
            i += 1
    return out


class Strings:
    name = "strings"
    tag = "STR"

    def read(self, given: DigInput) -> Found:
        program = given.program
        if program is None:
            raise Absent("no program given")
        found = Found()
        rows: list[tuple[object, ...]] = []
        counts: Counter[str] = Counter()
        for region in program.regions:
            if region.nobits:
                continue
            buf = program.data[region.offset : region.offset + region.size]
            for at, text in runs(buf):
                kind = classify(text)
                counts[kind] += 1
                offset, address = region.offset + at, region.vaddr + at
                rows.append((region.name, hexoff(offset), hex32(address), len(text), kind, escape(text)))
                if kind == "text":
                    continue
                name = escape(text)
                if kind == "assert path":
                    match = assert_path().search(text)
                    assert match is not None
                    name = match.group("path")
                elif kind == "printf label":
                    match = PRINTF_LABEL.match(text)
                    assert match is not None
                    name = match.group("label")
                found.finds.append(
                    Find(
                        name,
                        kind,
                        f"string in {region.name}",
                        MEANING[kind] if name == escape(text) else f"{MEANING[kind]}: {escape(text)}",
                        file_offset=offset,
                        address=address,
                        length=len(text),
                    )
                )
        found.tables["strings"] = (("region", "file_offset", "address", "length", "class", "text"), rows)
        found.report.append("strings " + str(len(rows)) + ": " + ", ".join(f"{k} {counts[k]}" for k in sorted(counts)))
        return found
