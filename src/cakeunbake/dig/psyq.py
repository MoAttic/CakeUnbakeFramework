"""Psy-Q debug files: the SYM symbol file of a linked program and the LNK record stream of an object.

A SYM file starts with `MND`, a version byte, a unit byte and three reserved bytes. Each record is an address
and a tag. Tags 1 and 2 carry a symbol or a label name. Tags from 0x80 carry source files, lines, functions,
blocks and COFF typed definitions. Fragments of the same records sometimes survive inside a cartridge image, and
the reader scans for runs of them too.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cakeunbake.dig.base import Absent, DigInput, Find, Found, Procedure, UnitEvidence
from cakeunbake.dig.language import language_of

CLASSES = {
    1: "auto",
    2: "external",
    3: "static",
    4: "register",
    6: "label",
    8: "struct_member",
    9: "argument",
    10: "struct_tag",
    11: "union_member",
    12: "union_tag",
    13: "typedef",
    15: "enum_tag",
    16: "enum_member",
    17: "register_argument",
    18: "bitfield",
    102: "end_struct",
}
BASE_TYPES = (
    "null",
    "void",
    "char",
    "short",
    "int",
    "long",
    "float",
    "double",
    "struct",
    "union",
    "enum",
    "enum_member",
    "unsigned char",
    "unsigned short",
    "unsigned int",
    "unsigned long",
)
_NAME = re.compile(r"[A-Za-z_.$][\w.$]*\Z", re.ASCII)
_DEBUG_TAGS = re.compile(rb"[\x88\x8c\x9c]")


class DecodeError(ValueError):
    """Bytes that are not a whole record."""


@dataclass
class Cursor:
    data: bytes
    pos: int
    limit: int

    def take(self, fmt: str) -> tuple[Any, ...]:
        size = struct.calcsize("<" + fmt)
        if self.pos + size > self.limit:
            raise DecodeError(f"truncated record at 0x{self.pos:x}")
        values = struct.unpack_from("<" + fmt, self.data, self.pos)
        self.pos += size
        return values

    def name(self) -> str:
        size = self.take("B")[0]
        if self.pos + size > self.limit:
            raise DecodeError(f"truncated name at 0x{self.pos:x}")
        raw = self.data[self.pos : self.pos + size]
        self.pos += size
        if any(c < 32 or c > 126 for c in raw):
            raise DecodeError("name holds a byte that is not printable")
        return raw.decode("ascii")


def decode(data: bytes, offset: int, limit: int | None = None) -> dict[str, Any]:
    """One whole record at an offset."""
    cur = Cursor(data, offset, len(data) if limit is None else limit)
    address, tag = cur.take("IB")
    row: dict[str, Any] = {"offset": offset, "address": address, "tag": tag}
    if tag in (1, 2):
        row.update(kind="symbol" if tag == 1 else "label", name=cur.name())
    elif tag in (0x8C, 0x9C):
        cur.take("HIHIi")
        if tag == 0x9C:
            cur.take("Ii")
        row.update(kind="function", line=cur.take("I")[0], file=cur.name(), name=cur.name())
        if not _NAME.fullmatch(row["name"]):
            raise DecodeError("function name is no identifier")
    elif tag in (0x94, 0x96):
        storage, type_code, size = cur.take("HHI")
        if storage not in CLASSES:
            raise DecodeError("unknown storage class")
        tag_name = ""
        if tag == 0x96:
            count = cur.take("H")[0]
            if count > 6:
                raise DecodeError("too many dimensions")
            cur.take("I" * count)
            tag_name = cur.name()
        row.update(
            kind=CLASSES[storage], type=BASE_TYPES[type_code & 15], size=size, tag_name=tag_name, name=cur.name()
        )
    elif tag == 0x88:
        row.update(kind="file", line=cur.take("I")[0], file=cur.name())
    elif tag in (0x86, 0x8E, 0x90, 0x92):
        row.update(kind={0x86: "line", 0x8E: "function_end", 0x90: "block_start", 0x92: "block_end"}[tag])
        cur.take("I")
    elif tag in (0x80, 0x82, 0x84):
        cur.take({0x80: "", 0x82: "B", 0x84: "H"}[tag])
        row.update(kind="line_delta")
    elif tag == 0x8A:
        row.update(kind="line_end")
    else:
        raise DecodeError(f"unsupported tag 0x{tag:x}")
    row["end"] = cur.pos
    return row


def parse_sym(data: bytes) -> list[dict[str, Any]]:
    if data[:3] != b"MND":
        raise DecodeError("no MND header")
    records = []
    pos = 8
    while pos < len(data):
        row = decode(data, pos)
        records.append(row)
        pos = row["end"]
    return records


def scan(data: bytes) -> list[dict[str, Any]]:
    """Runs of three or more debug records with a function among them, found anywhere in an image."""
    records: list[dict[str, Any]] = []
    cursor = 0
    for match in _DEBUG_TAGS.finditer(data, 4):
        pos = match.start() - 4
        if pos < cursor:
            continue
        run = []
        while pos < len(data):
            try:
                row = decode(data, pos)
            except DecodeError:
                break
            if row["kind"] in ("symbol", "label"):
                break
            run.append(row)
            pos = row["end"]
        if len(run) >= 3 and any(r["kind"] == "function" for r in run):
            records.extend(run)
            cursor = pos
    return records


def _found_from(records: list[dict[str, Any]], source: str) -> Found:
    found = Found()
    functions = sorted((r for r in records if r["kind"] == "function"), key=lambda r: r["address"])
    labels = sorted({r["address"] for r in records if r["kind"] in ("symbol", "label")})
    by_file: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        if r["kind"] in ("symbol", "label"):
            found.finds.append(
                Find(r["name"], "symbol", f"{source} 0x{r['offset']:x}", f"Psy-Q {r['kind']}", address=r["address"])
            )
        elif r["kind"] == "file":
            found.finds.append(Find(r["file"], "unit name", f"{source} 0x{r['offset']:x}", "Psy-Q source file"))
        elif r["kind"] in ("struct_tag", "union_tag", "enum_tag", "typedef") and not r["name"].startswith("."):
            found.finds.append(
                Find(r["name"], "type", f"{source} 0x{r['offset']:x}", f"Psy-Q {r['kind']}", length=r["size"])
            )
    starts = [f["address"] for f in functions]
    for k, fn in enumerate(functions):
        later = [a for a in [*starts[k + 1 :], *labels] if a > fn["address"]]
        size = min(later) - fn["address"] if later else 0
        found.procedures.append(Procedure(fn["name"], fn["address"], size, fn["file"], "psyq_sym"))
        found.finds.append(
            Find(
                fn["name"],
                "procedure",
                f"{source} 0x{fn['offset']:x}",
                f"Psy-Q function of {fn['file']}",
                address=fn["address"],
            )
        )
        by_file.setdefault(fn["file"], []).append(fn)
    for path in sorted(by_file, key=lambda p: min(f["address"] for f in by_file[p])):
        fns = by_file[path]
        ends = [p.address + p.size for p in found.procedures if p.unit == path]
        found.units.append(
            UnitEvidence(
                path=path,
                evidence="psyq_sym",
                code_start=min(f["address"] for f in fns),
                code_end=max(ends) if ends and all(p.size for p in found.procedures if p.unit == path) else None,
                procedures=len(fns),
                language=language_of(path),
            )
        )
    return found


class PsyqSym:
    name = "psyq_sym"
    tag = "PSY"

    def read(self, given: DigInput) -> Found:
        if given.sym:
            records: list[dict[str, Any]] = []
            for path in given.sym:
                records.extend(parse_sym(Path(path).read_bytes()))
            found = _found_from(records, "sym")
        elif given.program is not None:
            records = scan(given.program.data)
            if not records:
                raise Absent("no SYM file given and no Psy-Q records in the image")
            found = _found_from(records, "image")
        else:
            raise Absent("no SYM file and no program given")
        found.report.append(f"Psy-Q records {len(records)}, functions {len(found.procedures)}")
        return found


LNK_MAGIC = b"LNK"


def lnk_records(raw: bytes) -> list[tuple[str, tuple[Any, ...]]]:
    """The records of an LNK object after its four byte header, up to the end record."""
    if raw[:3] != LNK_MAGIC:
        raise DecodeError("no LNK header")
    out: list[tuple[str, tuple[Any, ...]]] = []
    i = 4

    def name_at(j: int) -> tuple[str, int]:
        size = raw[j]
        return raw[j + 1 : j + 1 + size].decode("latin-1"), j + 1 + size

    while i < len(raw):
        op = raw[i]
        if op == 0x00:
            out.append(("end", ()))
            break
        if op == 0x02:
            size = struct.unpack_from("<H", raw, i + 1)[0]
            out.append(("code", (size,)))
            i += 3 + size
        elif op == 0x06:
            out.append(("switch", (struct.unpack_from("<H", raw, i + 1)[0],)))
            i += 3
        elif op == 0x08:
            out.append(("bss", (struct.unpack_from("<I", raw, i + 1)[0],)))
            i += 5
        elif op == 0x0C:
            ident, section, offset = struct.unpack_from("<HHI", raw, i + 1)
            name, i = name_at(i + 9)
            out.append(("xdef", (ident, section, offset, name)))
        elif op == 0x0E:
            ident = struct.unpack_from("<H", raw, i + 1)[0]
            name, i = name_at(i + 3)
            out.append(("xref", (ident, name)))
        elif op == 0x10:
            ident, group, align = struct.unpack_from("<HHB", raw, i + 1)
            name, i = name_at(i + 6)
            out.append(("section", (ident, group, align, name)))
        elif op == 0x12:
            section, offset = struct.unpack_from("<HI", raw, i + 1)
            name, i = name_at(i + 7)
            out.append(("local", (section, offset, name)))
        elif op == 0x1C:
            number = struct.unpack_from("<H", raw, i + 1)[0]
            name, i = name_at(i + 3)
            out.append(("file", (number, name)))
        else:
            raise DecodeError(f"LNK opcode 0x{op:x} at 0x{i:x} is not read")
    return out


class PsyqLnk:
    name = "psyq_lnk"
    tag = "LNK"

    def read(self, given: DigInput) -> Found:
        if not given.lnk:
            raise Absent("no LNK object given")
        found = Found()
        for path in given.lnk:
            obj = Path(path).name
            records = lnk_records(Path(path).read_bytes())
            sections = {r[1][0]: r[1][3] for r in records if r[0] == "section"}
            files = [r[1][1] for r in records if r[0] == "file"]
            unit = files[0] if files else obj
            defs = [r[1] for r in records if r[0] in ("xdef", "local")]
            for rec in defs:
                section_id, offset, name = (rec[1], rec[2], rec[3]) if len(rec) == 4 else rec
                found.finds.append(
                    Find(
                        str(name),
                        "symbol",
                        f"lnk {obj}",
                        f"defined in {sections.get(section_id, section_id)} +0x{offset:x} of {unit}",
                    )
                )
            for file_name in files:
                found.finds.append(Find(file_name, "unit name", f"lnk {obj}", "Psy-Q object source file"))
            found.units.append(
                UnitEvidence(path=unit, evidence="psyq_lnk", procedures=len(defs), language=language_of(unit))
            )
        found.report.append(f"LNK objects {len(given.lnk)}")
        return found
