"""Synthetic fixtures made in memory: ELF programs and objects, debug records, cartridge ROMs and discs.

Every byte here is written by these functions. No fixture holds a byte of any game.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

SHF_WRITE, SHF_ALLOC, SHF_EXEC = 1, 2, 4
JR_RA = 0x03E00008
NOP = 0


def jal(target: int) -> int:
    return 0x0C000000 | ((target >> 2) & 0x3FFFFFF)


def leaf(value: int) -> list[int]:
    """addiu v0, zero, value; jr ra; nop"""
    return [0x24020000 | (value & 0xFFFF), JR_RA, NOP]


def caller(target: int | None) -> list[int]:
    """A function with a frame that calls one other function."""
    call = jal(target) if target is not None else 0x0C000000
    return [0x27BDFFE8, 0xAFBF0014, call, NOP, 0x8FBF0014, 0x27BD0018, JR_RA, NOP]


def lui(reg: int, value: int) -> int:
    return 0x3C000000 | (reg << 16) | (value & 0xFFFF)


def addiu(rt: int, rs: int, value: int) -> int:
    return 0x24000000 | (rs << 21) | (rt << 16) | (value & 0xFFFF)


def hi_lo(address: int) -> tuple[int, int]:
    lo = address & 0xFFFF
    hi = ((address + 0x8000) >> 16) & 0xFFFF
    return hi, lo


def pack(words: list[int], little: bool) -> bytes:
    return struct.pack(("<" if little else ">") + "I" * len(words), *words)


@dataclass
class Sec:
    name: str
    type: int = 1
    flags: int = 0
    addr: int = 0
    data: bytes = b""
    size: int | None = None
    align: int = 4
    entsize: int = 0


@dataclass
class Sym:
    name: str
    value: int = 0
    size: int = 0
    bind: int = 1
    type: int = 2
    section: str = ""


@dataclass
class Rel:
    section: str
    offset: int
    type: int
    symbol: str


@dataclass
class ElfSpec:
    little: bool
    sections: list[Sec] = field(default_factory=list)
    symbols: list[Sym] = field(default_factory=list)
    relocations: list[Rel] = field(default_factory=list)
    relocatable: bool = False
    entry: int = 0


def build_elf(spec: ElfSpec) -> bytes:
    end = "<" if spec.little else ">"
    sections = list(spec.sections)
    names = [""] + [s.name for s in sections]
    index = {s.name: i + 1 for i, s in enumerate(sections)}
    strtab = bytearray(b"\0")
    syms: list[tuple[int, int, int, int, int, int]] = [(0, 0, 0, 0, 0, 0)]
    sym_index: dict[str, int] = {}
    if spec.relocatable:
        for s in sections:
            sym_index["section:" + s.name] = len(syms)
            syms.append((0, 0, 0, 3, 0, index[s.name]))
    ordered = sorted(spec.symbols, key=lambda s: 0 if s.bind == 0 else 1)
    first_global = len(syms) + sum(1 for s in ordered if s.bind == 0)
    for s in ordered:
        name_off = len(strtab)
        strtab += s.name.encode() + b"\0"
        shndx = {"": 0, "UND": 0, "ABS": 0xFFF1}.get(s.section, index.get(s.section, 0))
        sym_index[s.name] = len(syms)
        syms.append((name_off, s.value, s.size, (s.bind << 4) | s.type, 0, shndx))
    symtab = b"".join(struct.pack(end + "IIIBBH", *s) for s in syms)
    rel_sections: list[Sec] = []
    if spec.relocations:
        by_target: dict[str, list[Rel]] = {}
        for r in spec.relocations:
            by_target.setdefault(r.section, []).append(r)
        for target, rels in by_target.items():
            body = b"".join(struct.pack(end + "II", r.offset, (sym_index[r.symbol] << 8) | r.type) for r in rels)
            rel_sections.append(Sec(".rel" + target, type=9, data=body, entsize=8))
    all_sections = (
        sections
        + rel_sections
        + [
            Sec(".symtab", type=2, data=symtab, entsize=16),
            Sec(".strtab", type=3, data=bytes(strtab)),
            Sec(".shstrtab", type=3),
        ]
    )
    names = [""] + [s.name for s in all_sections]
    shstrtab = bytearray(b"\0")
    name_offsets = [0]
    for n in names[1:]:
        name_offsets.append(len(shstrtab))
        shstrtab += n.encode() + b"\0"
    all_sections[-1].data = bytes(shstrtab)
    full_index = {s.name: i + 1 for i, s in enumerate(all_sections)}
    phnum = 0 if spec.relocatable else 1
    offset = 52 + 32 * phnum
    body = bytearray()
    placed: list[tuple[int, int]] = []
    anchor: tuple[int, int] | None = None
    for s in all_sections:
        size = len(s.data) if s.type != 8 else (s.size or 0)
        while (offset + len(body)) % max(s.align, 1):
            body.append(0)
        if not spec.relocatable and s.flags & SHF_ALLOC and s.type != 8:
            if anchor is None:
                anchor = (offset + len(body), s.addr)
            else:
                while offset + len(body) - anchor[0] < s.addr - anchor[1]:
                    body.append(0)
        placed.append((offset + len(body), size))
        if s.type != 8:
            body += s.data
    while (offset + len(body)) % 4:
        body.append(0)
    shoff = offset + len(body)
    headers = bytearray(40)
    for i, s in enumerate(all_sections):
        link = info = 0
        if s.type == 2:
            link = full_index[".strtab"]
            info = first_global
        elif s.type == 9:
            link = full_index[".symtab"]
            info = full_index[s.name[4:]]
        headers += struct.pack(
            end + "IIIIIIIIII",
            name_offsets[i + 1],
            s.type,
            s.flags,
            s.addr,
            placed[i][0],
            placed[i][1],
            link,
            info,
            s.align,
            s.entsize,
        )
    shnum = len(all_sections) + 1
    ident = b"\x7fELF" + bytes([1, 1 if spec.little else 2, 1]) + bytes(9)
    header = ident + struct.pack(
        end + "HHIIIIIHHHHHH",
        1 if spec.relocatable else 2,
        8,
        1,
        spec.entry,
        52 if phnum else 0,
        shoff,
        0x20924001 if spec.little else 0x20001101,
        52,
        32,
        phnum,
        40,
        shnum,
        shnum - 1,
    )
    program_headers = b""
    loaded = [(s, placed[i]) for i, s in enumerate(all_sections) if s.flags & SHF_ALLOC and s.type != 8]
    if phnum and not loaded:
        program_headers = bytes(32)
    elif phnum:
        first = min(loaded, key=lambda x: x[0].addr)
        last = max(loaded, key=lambda x: x[0].addr + x[1][1])
        filesz = last[1][0] + last[1][1] - first[1][0]
        memsz = max(s.addr + (s.size or len(s.data)) for s in all_sections if s.flags & SHF_ALLOC) - first[0].addr
        program_headers = struct.pack(
            end + "IIIIIIII", 1, first[1][0], first[0].addr, first[0].addr, filesz, memsz, 7, 16
        )
    return bytes(header + program_headers + body + headers)


def mdebug(little: bool, files: list[dict[str, object]], base: int) -> bytes:
    """An .mdebug record. Each file is {name, procs: [(name, address, size)], data: [(name, address, sc)]}.

    `base` is the file offset the record will sit at, since a linked program keeps absolute offsets.
    """
    end = "<" if little else ">"
    local_strings = bytearray()
    symbols: list[tuple[int, int, int]] = []
    fdrs = []

    def bits(st: int, sc: int, idx: int = 0) -> int:
        if little:
            return st | (sc << 6) | (idx << 12)
        return (st << 26) | (sc << 21) | idx

    for f in files:
        iss_base = len(local_strings)
        local_strings += str(f["name"]).encode() + b"\0"
        isym_base = len(symbols)
        procs = f.get("procs", [])
        data = f.get("data", [])
        assert isinstance(procs, list) and isinstance(data, list)
        for pname, address, size in procs:
            iss = len(local_strings) - iss_base
            local_strings += str(pname).encode() + b"\0"
            symbols.append((iss, address, bits(6, 1)))
            symbols.append((iss, size, bits(8, 1)))
        for dname, address, sc in data:
            iss = len(local_strings) - iss_base
            local_strings += str(dname).encode() + b"\0"
            symbols.append((iss, address, bits(2, sc)))
        lang = 0
        fbits = lang if little else lang << 27
        adr = procs[0][1] if procs else 0
        fdrs.append(
            struct.pack(
                end + "IiiiiiiiiiHHiiiiIii",
                adr,
                0,
                iss_base,
                0,
                isym_base,
                len(symbols) - isym_base,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                fbits,
                0,
                0,
            )
        )
    header_size = 96
    sym_off = base + header_size
    sym_bytes = b"".join(struct.pack(end + "iII", *s) for s in symbols)
    ss_off = sym_off + len(sym_bytes)
    fd_off = ss_off + len(local_strings)
    fd_bytes = b"".join(fdrs)
    counts = [0] * 25
    counts[0] = 0x7009
    counts[9], counts[10] = len(symbols), sym_off
    counts[15], counts[16] = len(local_strings), ss_off
    counts[17], counts[18] = 0, fd_off + len(fd_bytes)
    counts[19], counts[20] = len(files), fd_off
    head = struct.pack(end + "hhiiiiiiiiiiiiiiiiiiiiiii", *counts)
    return head + sym_bytes + bytes(local_strings) + fd_bytes


def stabs(little: bool, units: list[tuple[str, int, list[tuple[str, int]]]], end_address: int) -> tuple[bytes, bytes]:
    end = "<" if little else ">"
    strings = bytearray(b"\0")
    entries = []

    def add(kind: int, text: str, value: int) -> None:
        strx = 0
        if text:
            strx = len(strings)
            strings.extend(text.encode() + b"\0")
        entries.append(struct.pack(end + "IBBHI", strx, kind, 0, 0, value))

    for name, address, funs in units:
        add(0x64, name, address)
        for fname, faddr in funs:
            add(0x24, f"{fname}:F(0,1)", faddr)
    add(0x64, "", end_address)
    header = struct.pack(end + "IBBHI", 0, 0, 0, len(entries), len(strings))
    return header + b"".join(entries), bytes(strings)


def n64_rom(code: bytes, data: bytes, entry: int = 0x80000400, title: str = "SYNTHETIC TEST") -> bytes:
    header = bytearray(0x40)
    struct.pack_into(">I", header, 0, 0x80371240)
    struct.pack_into(">I", header, 0x08, entry)
    struct.pack_into(">I", header, 0x10, 0x12345678)
    header[0x20:0x34] = title.encode().ljust(20, b" ")
    header[0x3B:0x3F] = b"NSYE"
    rom = bytes(header) + bytes(0x1000 - 0x40) + code + data
    return rom + bytes(-len(rom) % 16)


def swap_v64(rom: bytes) -> bytes:
    out = bytearray(rom)
    out[0::2], out[1::2] = rom[1::2], rom[0::2]
    return bytes(out)


def swap_n64(rom: bytes) -> bytes:
    count = len(rom) // 4
    return struct.pack(f"<{count}I", *struct.unpack(f">{count}I", rom))


def iso(files: dict[str, bytes]) -> bytes:
    """A 2048 byte sector ISO 9660 volume with every file in the root folder."""
    sector = 2048
    names = sorted(files)
    first_file = 19
    lbas = {}
    lba = first_file
    for name in names:
        lbas[name] = lba
        lba += max(1, (len(files[name]) + sector - 1) // sector)
    total = lba

    def record(name: bytes, extent: int, size: int, folder: bool) -> bytes:
        length = 33 + len(name) + (1 - len(name) % 2)
        out = bytearray(length)
        out[0] = length
        struct.pack_into("<I", out, 2, extent)
        struct.pack_into(">I", out, 6, extent)
        struct.pack_into("<I", out, 10, size)
        struct.pack_into(">I", out, 14, size)
        out[25] = 2 if folder else 0
        out[32] = len(name)
        out[33 : 33 + len(name)] = name
        return bytes(out)

    root = record(b"\x00", 18, sector, True) + record(b"\x01", 18, sector, True)
    for name in names:
        root += record(f"{name};1".encode(), lbas[name], len(files[name]), False)
    image = bytearray(total * sector)
    pvd = bytearray(sector)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[8:40] = b"PLAYSTATION".ljust(32)
    pvd[40:72] = b"SYNTHETIC".ljust(32)
    struct.pack_into("<I", pvd, 80, total)
    struct.pack_into("<H", pvd, 128, sector)
    pvd[156:190] = record(b"\x00", 18, sector, True)
    image[16 * sector : 17 * sector] = pvd
    image[17 * sector] = 255
    image[17 * sector + 1 : 17 * sector + 6] = b"CD001"
    image[18 * sector : 18 * sector + len(root)] = root
    for name in names:
        start = lbas[name] * sector
        image[start : start + len(files[name])] = files[name]
    return bytes(image)


def sym_file(records: list[bytes]) -> bytes:
    return b"MND\x01\x00\x00\x00\x00" + b"".join(records)


def sym_symbol(address: int, name: str, tag: int = 1) -> bytes:
    return struct.pack("<IB", address, tag) + bytes([len(name)]) + name.encode()


def sym_file_record(address: int, path: str) -> bytes:
    return struct.pack("<IBI", address, 0x88, 1) + bytes([len(path)]) + path.encode()


def sym_function(address: int, path: str, name: str) -> bytes:
    body = struct.pack("<IBHIHIiI", address, 0x8C, 29, 0x18, 31, 0x80000000, -4, 10)
    return body + bytes([len(path)]) + path.encode() + bytes([len(name)]) + name.encode()


def sym_function_end(address: int) -> bytes:
    return struct.pack("<IBI", address, 0x8E, 20)


def sym_struct(name: str, members: list[tuple[str, int]]) -> bytes:
    out = struct.pack("<IBHHI", 0, 0x96, 10, 8, sum(s for _, s in members)) + struct.pack("<H", 0)
    out += bytes([len(name)]) + name.encode() + bytes([len(name)]) + name.encode()
    for member, size in members:
        out += struct.pack("<IBHHI", 0, 0x94, 8, 4, size) + bytes([len(member)]) + member.encode()
    return out


def lnk_object(source: str, defs: list[tuple[str, int]]) -> bytes:
    out = bytearray(b"LNK\x02")
    out += b"\x10" + struct.pack("<HHB", 1, 0, 8) + bytes([5]) + b".text"
    out += b"\x1c" + struct.pack("<H", 1) + bytes([len(source)]) + source.encode()
    for i, (name, offset) in enumerate(defs):
        out += b"\x0c" + struct.pack("<HHI", i + 2, 1, offset) + bytes([len(name)]) + name.encode()
    out += b"\x02" + struct.pack("<H", 4) + b"\0\0\0\0"
    out += b"\x00"
    return bytes(out)
