"""The `.mdebug` record: MIPS ECOFF symbolic debug data (HDRR, FDR, SYMR, EXTR).

It names every compiled unit with its procedures and its static and global data. The record layouts and the
storage class codes are those of the ECOFF symbolic header. Bit fields read from the low bit on a little endian
program and from the high bit on a big endian one.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from cakeunbake.binary.elf import Elf, cstring
from cakeunbake.dig.base import Absent, DigInput, Find, Found, Procedure, UnitEvidence, hex32
from cakeunbake.dig.language import language_of

MAGIC = 0x7009
HDRR = "hhiiiiiiiiiiiiiiiiiiiiiii"
FDR = "IiiiiiiiiiHHiiiiIii"
FDR_SIZE = 72
SYMR_SIZE = 12
EXTR_SIZE = 16
ST = {
    0: "stNil",
    1: "stGlobal",
    2: "stStatic",
    3: "stParam",
    4: "stLocal",
    5: "stLabel",
    6: "stProc",
    7: "stBlock",
    8: "stEnd",
    9: "stMember",
    10: "stTypedef",
    11: "stFile",
    14: "stStaticProc",
    15: "stConstant",
}
SC = {
    0: "scNil",
    1: "scText",
    2: "scData",
    3: "scBss",
    4: "scRegister",
    5: "scAbs",
    6: "scUndefined",
    13: "scSData",
    14: "scSBss",
    15: "scRData",
    17: "scCommon",
    18: "scSCommon",
    27: "scRConst",
}
LANGUAGES = {0: "C", 1: "Pascal", 2: "Fortran", 3: "ASM", 4: "Machine", 9: "C", 10: "C++"}
DATA_CLASSES = {"scData", "scBss", "scSData", "scSBss", "scRData", "scCommon", "scSCommon", "scRConst"}


@dataclass(frozen=True)
class Sym:
    iss: int
    value: int
    st: str
    sc: str


@dataclass(frozen=True)
class File:
    fd: int
    name: str
    iss_base: int
    isym_base: int
    csym: int
    language: str


def _fields(bits: int, little: bool) -> tuple[str, str]:
    if little:
        st, sc = bits & 0x3F, (bits >> 6) & 0x1F
    else:
        st, sc = bits >> 26, (bits >> 21) & 0x1F
    return ST.get(st, str(st)), SC.get(sc, str(sc))


class Mdebug:
    name = "mdebug"
    tag = "MDB"

    def read(self, given: DigInput) -> Found:
        program = given.program
        if program is None or program.elf is None:
            raise Absent("the program is no ELF")
        section = program.elf.section(".mdebug")
        if section is None:
            raise Absent("no .mdebug section")
        return read_mdebug(program.elf, section.offset)


def read_mdebug(elf: Elf, base: int) -> Found:
    data, end, little = elf.data, elf.end, elf.little
    head = struct.unpack_from(end + HDRR, data, base)
    if head[0] & 0xFFFF != MAGIC:
        raise Absent(f"bad HDRR magic 0x{head[0] & 0xFFFF:x}")
    isym_max, sym_off = head[9], head[10]
    ss_off, ssext_off = head[16], head[18]
    ifd_max, fd_off = head[19], head[20]
    iext_max, ext_off = head[23], head[24]

    def at(offset: int) -> int:
        """HDRR offsets are file offsets in a linked program and section relative in some objects."""
        return offset if base <= offset < len(data) else base + offset

    ss, ssext = at(ss_off), at(ssext_off)
    symbols = []
    for i in range(isym_max):
        iss, value, bits = struct.unpack_from(end + "iII", data, at(sym_off) + i * SYMR_SIZE)
        symbols.append(Sym(iss, value, *_fields(bits, little)))
    files = []
    for fd in range(ifd_max):
        values = struct.unpack_from(end + FDR, data, at(fd_off) + fd * FDR_SIZE)
        rss, iss_base, isym_base, csym, bits = values[1], values[2], values[4], values[5], values[16]
        lang = bits & 0x1F if little else bits >> 27
        name = cstring(data, ss + iss_base + rss) if rss >= 0 else ""
        files.append(File(fd, name, iss_base, isym_base, csym, LANGUAGES.get(lang, "")))

    found = Found()
    proc_rows: list[tuple[object, ...]] = []
    data_rows: list[tuple[object, ...]] = []
    for file in files:
        stack: list[tuple[bool, int, str]] = []
        procs: list[tuple[str, int, int]] = []
        data_count = 0
        for sym in symbols[file.isym_base : file.isym_base + file.csym]:
            text = cstring(data, ss + file.iss_base + sym.iss) if sym.iss >= 0 else ""
            if sym.st in ("stProc", "stStaticProc"):
                stack.append((True, sym.value, text))
            elif sym.st in ("stBlock", "stFile"):
                stack.append((False, sym.value, text))
            elif sym.st == "stEnd" and stack:
                is_proc, start, proc_name = stack.pop()
                if is_proc and sym.sc == "scText":
                    procs.append((proc_name, start, sym.value))
            elif sym.st in ("stStatic", "stGlobal") and sym.sc in DATA_CLASSES and text:
                data_count += 1
                data_rows.append((file.fd, text, hex32(sym.value), sym.sc))
                found.finds.append(
                    Find(
                        text,
                        "data symbol",
                        f"mdebug fd {file.fd}",
                        f"{sym.st} {sym.sc} of {file.name}",
                        address=sym.value,
                    )
                )
        for proc_name, start, size in procs:
            found.procedures.append(Procedure(proc_name, start, size, file.name, "mdebug"))
            proc_rows.append((file.fd, proc_name, hex32(start), size))
            found.finds.append(
                Find(
                    proc_name,
                    "procedure",
                    f"mdebug fd {file.fd}",
                    f"procedure of {file.name}",
                    file_offset=elf.offset_of(start),
                    address=start,
                    length=size,
                )
            )
        if not file.name:
            continue
        found.finds.append(Find(file.name, "unit name", f"mdebug fd {file.fd}", "compiled unit"))
        found.units.append(
            UnitEvidence(
                path=file.name,
                evidence="mdebug",
                code_start=min(p[1] for p in procs) if procs else None,
                code_end=max(p[1] + p[2] for p in procs) if procs else None,
                procedures=len(procs),
                data_symbols=data_count,
                language=language_of(file.name) or file.language,
            )
        )
    for i in range(iext_max):
        o = at(ext_off) + i * EXTR_SIZE
        ifd = struct.unpack_from(end + "h", data, o + 2)[0]
        iss, value, bits = struct.unpack_from(end + "iII", data, o + 4)
        st, sc = _fields(bits, little)
        text = cstring(data, ssext + iss) if iss >= 0 else ""
        if text and sc in DATA_CLASSES:
            unit = files[ifd].name if 0 <= ifd < len(files) else ""
            found.finds.append(Find(text, "data symbol", f"mdebug ext {i}", f"{st} {sc} of {unit}", address=value))
    found.tables["mdebug-procedures"] = (("fd", "name", "address", "size"), proc_rows)
    found.tables["mdebug-data"] = (("fd", "name", "address", "class"), data_rows)
    found.report.append(f"units {len(files)}, procedures {len(proc_rows)}, data symbols {len(data_rows)}")
    return found
