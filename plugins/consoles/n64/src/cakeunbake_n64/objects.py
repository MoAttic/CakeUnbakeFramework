"""The object passes: pick a draft, cut a text section, drop relocations, trim text."""

from __future__ import annotations

import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from cakeunbake.plugin import PluginError
from cakeunbake_n64.elf32 import SHT_NOBITS, SHT_PROGBITS, SHT_REL, SHT_RELA, SHT_SYMTAB, ElfObject, Section, string

SKIPPED = (".pdr", ".comment", ".mdebug", ".reginfo", ".gnu.attributes")
RELOCATED_FIELDS = {2: 0xFFFFFFFF, 4: 0x03FFFFFF, 5: 0xFFFF, 6: 0xFFFF}
ALLOCATED = 2


def _clear_fields(obj: ElfObject, table: Section) -> None:
    """Zero the field each REL entry names."""
    target = obj.sections[table.info]
    for place, _, kind in obj.relocations(table):
        mask = RELOCATED_FIELDS.get(kind)
        if mask is None:
            raise PluginError(f"{obj.path}: relocation type {kind} is not one a ROM-held object keeps")
        word = struct.unpack_from(">I", obj.data, target.offset + place)[0] & ~mask
        struct.pack_into(">I", obj.data, target.offset + place, word)


def unrelocate(raw: bytes, path: str) -> bytes:
    """Zero the field each REL entry names, empty the REL sections and stop loading read-only data sections.

    A relocatable object the image holds before its link keeps its relocated fields at zero and carries no
    relocations, so the link lays its bytes down as they are. The compiler's own read-only data is the image's
    already, in the data the file stands over, so those sections are not loaded.
    """
    obj = ElfObject(raw, path)
    for index, section in enumerate(obj.sections):
        if obj.name(section).startswith((".rodata", ".rdata")):
            section.flags &= ~ALLOCATED
        if section.kind == SHT_REL:
            _clear_fields(obj, section)
            obj.data[section.offset : section.offset + section.size] = bytes(section.size)
            section.size = 0
        obj.store(index)
    return bytes(obj.data)


class _Cutter:
    """An object whose text sections are cut: new section names collect until the table is written again."""

    def __init__(self, raw: bytes, path: str) -> None:
        self.obj = ElfObject(raw, path)
        self.names = bytearray(self.obj.names)

    def _pad(self, width: int) -> None:
        self.obj.data += bytes(-len(self.obj.data) % width)

    def _find(self, old: str, size: int) -> int:
        """The index of `.text.<old>`, refused unless it can be cut after `size` bytes."""
        sections = self.obj.sections
        wanted = ".text." + old
        index = next((i for i, s in enumerate(sections) if string(self.names, s.name_at) == wanted), None)
        if index is None:
            raise PluginError(f"{self.obj.path}: no section {wanted} to cut at {size}")
        head = sections[index]
        if not 0 < size < head.size:
            raise PluginError(f"{self.obj.path}: {wanted} is {head.size} bytes, not more than the cut at {size}")
        if any(s.kind in (SHT_RELA, SHT_REL) and s.info == index and s.size for s in sections):
            raise PluginError(
                f"{self.obj.path}: {wanted} still has relocations: a cut section needs an unrelocated object"
            )
        return index

    def _move_symbols(self, old: int, new: int, size: int) -> None:
        for table in [s for s in self.obj.sections if s.kind == SHT_SYMTAB]:
            for symbol in list(self.obj.symbols(table)):
                if symbol.section == old and symbol.value >= size:
                    struct.pack_into(">I", self.obj.data, symbol.at + 4, symbol.value - size)
                    struct.pack_into(">H", self.obj.data, symbol.at + 14, new)

    def cut(self, old: str, size: int, new: str) -> None:
        index = self._find(old, size)
        head = self.obj.sections[index]
        self._pad(16)
        rest = bytes(self.obj.data[head.offset + size : head.offset + head.size])
        tail = Section(len(self.names), head.kind, head.flags, 0, len(self.obj.data), len(rest), 0, 0, 4, 0)
        self.obj.sections.append(tail)
        self.names += (".text." + new).encode() + b"\0"
        self.obj.data += rest
        head.size = size
        head.align = min(head.align, 4)
        self._move_symbols(index, len(self.obj.sections) - 1, size)

    def finish(self) -> bytes:
        """The object with its names and its section table written at the end."""
        obj = self.obj
        self._pad(4)
        names = obj.sections[obj.names_index]
        names.offset, names.size = len(obj.data), len(self.names)
        obj.data += self.names
        self._pad(4)
        struct.pack_into(">I", obj.data, 32, len(obj.data))
        struct.pack_into(">H", obj.data, 48, len(obj.sections))
        obj.data += b"".join(section.pack() for section in obj.sections)
        return bytes(obj.data)


def textcut(raw: bytes, path: str, cuts: list[str]) -> bytes:
    """Cut `.text.<section>` after `size` bytes for each `section:size:next` entry; the rest becomes `.text.<next>`.

    A function the image holds in several runs is one `.text.<function>` in the object. Each cut lets the link
    script lay every run at its own address. An object whose relocations are gone has no field that names a cut
    section; any relocation left against one is refused.
    """
    cutter = _Cutter(raw, path)
    for entry in cuts:
        old, size, new = entry.split(":")
        cutter.cut(old, int(size), new)
    return cutter.finish()


def trim_text(raw: bytes, path: str, size: int) -> bytes:
    """The `.text` size of an object cut to `size` bytes when the bytes past it are zero.

    The object then assembles to a text the image's slot holds in full. Any other object comes back as it is.
    """
    obj = ElfObject(raw, path)
    index = next((i for i, s in enumerate(obj.sections) if obj.name(s) == ".text"), None)
    if index is None:
        return raw
    text = obj.sections[index]
    if text.size > size and not obj.body(text)[size:].strip(b"\0"):
        text.size = size
        obj.store(index)
    return bytes(obj.data)


class Facts(NamedTuple):
    """What decides whether a draft object can stand in for the matching one."""

    sizes: dict[str, int]
    symbols: set[tuple[str, str, int]]
    data: dict[str, bytes]
    relocs: set[tuple[str, int, int, str]]
    undefined: set[str]


def read_facts(path: str) -> Facts:
    obj = ElfObject(Path(path).read_bytes(), path)
    kept = [(obj.name(s), s) for s in obj.sections if obj.name(s) not in SKIPPED]
    facts = Facts(
        {name: s.size for name, s in kept if s.kind in (SHT_PROGBITS, SHT_NOBITS)},
        set(),
        {name: obj.body(s) for name, s in kept if s.kind == SHT_PROGBITS},
        set(),
        set(),
    )
    table: dict[tuple[int, int], str] = {}
    for k, section in enumerate(obj.sections):
        if section.kind != SHT_SYMTAB:
            continue
        strings = obj.body(obj.sections[section.link])
        for j, symbol in enumerate(obj.symbols(section)):
            name = table[(k, j)] = string(strings, symbol.name_at)
            if symbol.section == 0 and name and j and symbol.info >> 4:
                facts.undefined.add(name)
            defined = 0 < symbol.section < 0xFF00 and symbol.info & 15 not in (3, 4)
            if defined and name and not name.startswith(".L"):
                facts.symbols.add((name, obj.name(obj.sections[symbol.section]), symbol.value))
    for section in obj.sections:
        if section.kind == SHT_REL and obj.name(obj.sections[section.info]) not in SKIPPED:
            target = obj.name(obj.sections[section.info])
            for offset, symbol_index, kind in obj.relocations(section):
                facts.relocs.add((target, offset, kind, table.get((section.link, symbol_index), "")))
    return facts


def _pad_text(raw: str, out: str, size: int, ld: str) -> None:
    """Link `raw` to `out` with its text filled to `size`: `ld -r` keeps the relocations."""
    with tempfile.TemporaryDirectory() as scratch:
        script = Path(scratch) / "pad.lds"
        script.write_text(f"SECTIONS {{ .text : {{ *(.text) . = {size}; }} }}\n", encoding="utf-8")
        subprocess.run([ld, "-r", "-T", str(script), "-o", out, raw], check=True)


def _keeps_size(draft: Facts, matching: Facts) -> bool:
    """The draft differs only in a text no longer than the image's."""
    others = [{k: v for k, v in f.sizes.items() if k != ".text"} for f in (draft, matching)]
    return others[0] == others[1] and draft.sizes.get(".text", 0) <= matching.sizes.get(".text", 0)


def nm_pick(raw: str, matching: str, out: str, ld: str) -> str:
    """Pick the object a unit links as: the draft `raw` or the `matching` one, and write it to `out`.

    A draft may stand in when its unit keeps its size: the same sections but a text no longer than the image's,
    filled with zeros up to it. Then every unit starts where it did, the link script needs no change and the image
    keeps its size. A draft that makes its unit's text or data longer leaves the matching object in. Beside `out`
    a `.pick` file holds the verdict. Returns the verdict line.
    """
    a, b = read_facts(raw), read_facts(matching)
    # a draft naming a symbol the unit does not (a fuzzy draft's own data name) cannot link to this image
    missing = sorted(a.undefined - b.undefined - {x[0] for x in b.symbols})
    pick = matching
    if missing:
        verdict = "left-out undefined " + " ".join(missing[:3])
    elif a == b:
        verdict = "same"
    elif (a.sizes, a.symbols) == (b.sizes, b.symbols):
        verdict, pick = "draft", raw
    elif _keeps_size(a, b):
        _pad_text(raw, out, b.sizes[".text"], ld)
        moved = len({sym[0] for sym in a.symbols ^ b.symbols})
        verdict, pick = f"draft-padded {b.sizes['.text'] - a.sizes.get('.text', 0)} bytes, {moved} symbols move", ""
    else:
        grown = [k for k in sorted(set(a.sizes) | set(b.sizes)) if a.sizes.get(k, 0) != b.sizes.get(k, 0)]
        why = " ".join(f"{k}:{b.sizes.get(k, 0)}->{a.sizes.get(k, 0)}" for k in grown)
        verdict = "left-out " + (why or "symbols moved")
    if pick:
        shutil.copyfile(pick, out)
    line = f"{verdict} {out}"
    Path(out + ".pick").write_text(line + "\n", encoding="utf-8")
    return line
