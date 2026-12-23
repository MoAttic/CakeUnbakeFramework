"""Passes over big endian ELF32 relocatable objects: pick a draft, cut a text section, drop relocations, trim text."""

from __future__ import annotations

import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from cakeunbake.plugin import PluginError

SECTION = ">IIIIIIIIII"
SHT_SYMTAB = 2
SHT_REL = 9
SHT_RELA = 4
SKIPPED = (".pdr", ".comment", ".mdebug", ".reginfo", ".gnu.attributes")
RELOCATED_FIELDS = {2: 0xFFFFFFFF, 4: 0x03FFFFFF, 5: 0xFFFF, 6: 0xFFFF}


class Layout(NamedTuple):
    shoff: int
    shentsize: int
    shnum: int
    shstrndx: int


def layout(raw: bytes | bytearray, path: str) -> Layout:
    """The section table of a 32 bit big endian ELF object."""
    if len(raw) < 52 or raw[:4] != b"\x7fELF" or raw[4] != 1 or raw[5] != 2:
        raise PluginError(f"{path} is not a 32-bit big-endian ELF object")
    return Layout(
        struct.unpack_from(">I", raw, 32)[0],
        struct.unpack_from(">H", raw, 46)[0],
        struct.unpack_from(">H", raw, 48)[0],
        struct.unpack_from(">H", raw, 50)[0],
    )


def unrelocate(raw: bytes, path: str) -> bytes:
    """Zero the field each REL entry names, empty the REL sections and stop loading read-only data sections.

    A relocatable object the image holds before its link keeps its relocated fields at zero and carries no
    relocations, so the link lays its bytes down as they are. The compiler's own read-only data is the image's
    already, in the data the file stands over, so those sections are not loaded.
    """
    out = bytearray(raw)
    shoff, shentsize, shnum, shstrndx = layout(out, path)
    sections = [struct.unpack_from(SECTION, out, shoff + i * shentsize) for i in range(shnum)]
    names = sections[shstrndx]
    for index, (name, kind, flags, _addr, off, size, _link, info, _align, _entsize) in enumerate(sections):
        called = bytes(out[names[4] + name : out.index(0, names[4] + name)])
        if called.startswith((b".rodata", b".rdata")):
            struct.pack_into(">I", out, shoff + index * shentsize + 8, flags & ~2)
        if kind != SHT_REL:
            continue
        target = sections[info]
        for at in range(off, off + size, 8):
            place, what = struct.unpack_from(">II", out, at)
            mask = RELOCATED_FIELDS.get(what & 255)
            if mask is None:
                raise PluginError(f"{path}: relocation type {what & 255} is not one a ROM-held object keeps")
            word = struct.unpack_from(">I", out, target[4] + place)[0] & ~mask
            struct.pack_into(">I", out, target[4] + place, word)
        out[off : off + size] = bytes(size)
        struct.pack_into(">I", out, shoff + index * shentsize + 20, 0)
    return bytes(out)


def textcut(raw: bytes, path: str, cuts: list[str]) -> bytes:
    """Cut `.text.<section>` after `size` bytes for each `section:size:next` entry; the rest becomes `.text.<next>`.

    A function the image holds in several runs is one `.text.<function>` in the object. Each cut lets the link
    script lay every run at its own address. An object whose relocations are gone has no field that names a cut
    section; any relocation left against one is refused.
    """
    out = bytearray(raw)
    shoff, shentsize, shnum, shstrndx = layout(out, path)
    sections = [list(struct.unpack_from(SECTION, out, shoff + i * shentsize)) for i in range(shnum)]
    names = bytearray(out[sections[shstrndx][4] : sections[shstrndx][4] + sections[shstrndx][5]])

    def called(section: list[int]) -> str:
        return names[section[0] : names.index(0, section[0])].decode()

    for cut in cuts:
        old, size_text, new = cut.split(":")
        size = int(size_text)
        index = next((i for i, section in enumerate(sections) if called(section) == ".text." + old), None)
        if index is None:
            raise PluginError(f"{path}: no section .text.{old} to cut at {size}")
        head = sections[index]
        if not 0 < size < head[5]:
            raise PluginError(f"{path}: .text.{old} is {head[5]} bytes, not more than the cut at {size}")
        if any(s[1] in (SHT_RELA, SHT_REL) and s[7] == index and s[5] for s in sections):
            raise PluginError(f"{path}: .text.{old} still has relocations: a cut section needs an unrelocated object")
        while len(out) % 16:
            out.append(0)
        rest = bytes(out[head[4] + size : head[4] + head[5]])
        sections.append([len(names), head[1], head[2], 0, len(out), len(rest), 0, 0, 4, 0])
        names += (".text." + new).encode() + b"\0"
        out += rest
        head[5] = size
        head[8] = min(head[8], 4)
        for section in sections:
            if section[1] == SHT_SYMTAB:
                for at in range(section[4], section[4] + section[5], 16):
                    value = struct.unpack_from(">I", out, at + 4)[0]
                    shndx = struct.unpack_from(">H", out, at + 14)[0]
                    if shndx == index and value >= size:
                        struct.pack_into(">I", out, at + 4, value - size)
                        struct.pack_into(">H", out, at + 14, len(sections) - 1)
    while len(out) % 4:
        out.append(0)
    sections[shstrndx][4], sections[shstrndx][5] = len(out), len(names)
    out += names
    while len(out) % 4:
        out.append(0)
    struct.pack_into(">I", out, 32, len(out))
    struct.pack_into(">H", out, 48, len(sections))
    for section in sections:
        out += struct.pack(SECTION, *section)
    return bytes(out)


def trim_text(raw: bytes, path: str, size: int) -> bytes:
    """The `.text` size of an object cut to `size` bytes when the bytes past it are zero.

    The object then assembles to a text the image's slot holds in full. Any other object comes back as it is.
    """
    data = bytearray(raw)
    shoff, shentsize, shnum, shstrndx = layout(data, path)
    names = struct.unpack_from(">I", data, shoff + shstrndx * shentsize + 16)[0]
    text = [
        shoff + k * shentsize
        for k in range(shnum)
        if data[names + struct.unpack_from(">I", data, shoff + k * shentsize)[0] :].split(b"\0")[0] == b".text"
    ]
    start, length = struct.unpack_from(">II", data, text[0] + 16) if text else (0, 0)
    if text and length > size and not data[start + size : start + length].strip(b"\0"):
        struct.pack_into(">I", data, text[0] + 20, size)
    return bytes(data)


class Facts(NamedTuple):
    """What decides whether a draft object can stand in for the matching one."""

    sizes: dict[str, int]
    symbols: set[tuple[str, str, int]]
    data: dict[str, bytes]
    relocs: set[tuple[str, int, int, str]]
    undefined: set[str]


def read_facts(path: str) -> Facts:
    d = Path(path).read_bytes()
    shoff, shentsize, shnum, shstrndx = layout(d, path)
    rows = [struct.unpack_from(">10I", d, shoff + k * shentsize) for k in range(shnum)]
    names = d[rows[shstrndx][4] : rows[shstrndx][4] + rows[shstrndx][5]]

    def name(r: tuple[int, ...]) -> str:
        return names[r[0] :].split(b"\0")[0].decode()

    sizes = {name(r): r[5] for r in rows if r[1] in (1, 8) and name(r) not in SKIPPED}
    data = {name(r): d[r[4] : r[4] + r[5]] for r in rows if r[1] == 1 and name(r) not in SKIPPED}
    symbols: set[tuple[str, str, int]] = set()
    table: dict[tuple[int, int], str] = {}
    undefined: set[str] = set()
    for k, r in enumerate(rows):
        if r[1] != SHT_SYMTAB:
            continue
        strs = d[rows[r[6]][4] : rows[r[6]][4] + rows[r[6]][5]]
        for j in range(r[5] // 16):
            n, v, _z, i, _o, sh = struct.unpack_from(">IIIBBH", d, r[4] + 16 * j)
            s = strs[n:].split(b"\0")[0].decode()
            table[(k, j)] = s
            if sh == 0 and s and j and i >> 4:
                undefined.add(s)
            if 0 < sh < 0xFF00 and i & 15 not in (3, 4) and s and not s.startswith(".L"):
                symbols.add((s, name(rows[sh]), v))
    relocs: set[tuple[str, int, int, str]] = set()
    for r in rows:
        if r[1] == SHT_REL and name(rows[r[7]]) not in SKIPPED:
            for j in range(r[5] // 8):
                off, info = struct.unpack_from(">II", d, r[4] + 8 * j)
                relocs.add((name(rows[r[7]]), off, info & 255, table.get((r[6], info >> 8), "")))
    return Facts(sizes, symbols, data, relocs, undefined)


def nm_pick(raw: str, matching: str, out: str, ld: str) -> str:
    """Pick the object a unit links as: the draft `raw` or the `matching` one, and write it to `out`.

    A draft may stand in when its unit keeps its size: the same sections but a text no longer than the image's,
    filled with zeros up to it. Then every unit starts where it did, the link script needs no change and the image
    keeps its size. A draft that makes its unit's text or data longer leaves the matching object in. Beside `out`
    a `.pick` file holds the verdict. Returns the verdict line.
    """
    a, b = read_facts(raw), read_facts(matching)

    def rest(sizes: dict[str, int]) -> dict[str, int]:
        return {k: v for k, v in sizes.items() if k != ".text"}

    missing = sorted(a.undefined - b.undefined - {x[0] for x in b.symbols})
    pick: str | None
    if missing:
        # a draft naming a symbol the unit does not (a fuzzy draft's own data name) cannot link to this image
        verdict, pick = "left-out undefined " + " ".join(missing[:3]), matching
    elif a == b:
        verdict, pick = "same", matching
    elif a[:2] == b[:2]:
        verdict, pick = "draft", raw
    elif rest(a.sizes) == rest(b.sizes) and a.sizes.get(".text", 0) <= b.sizes.get(".text", 0):
        # ld -r keeps the relocations, which a section replaced in place would lose
        with tempfile.TemporaryDirectory() as scratch:
            script = Path(scratch) / "pad.lds"
            script.write_text(
                "SECTIONS { .text : { *(.text) . = " + str(b.sizes[".text"]) + "; } }\n", encoding="utf-8"
            )
            subprocess.run([ld, "-r", "-T", str(script), "-o", out, raw], check=True)
        moved = len({sym[0] for sym in a.symbols ^ b.symbols})
        verdict, pick = f"draft-padded {b.sizes['.text'] - a.sizes.get('.text', 0)} bytes, {moved} symbols move", None
    else:
        grown = [k for k in sorted(set(a.sizes) | set(b.sizes)) if a.sizes.get(k, 0) != b.sizes.get(k, 0)]
        why = " ".join(f"{k}:{b.sizes.get(k, 0)}->{a.sizes.get(k, 0)}" for k in grown)
        verdict, pick = "left-out " + (why or "symbols moved"), matching
    if pick:
        shutil.copyfile(pick, out)
    line = f"{verdict} {out}"
    Path(out + ".pick").write_text(line + "\n", encoding="utf-8")
    return line
