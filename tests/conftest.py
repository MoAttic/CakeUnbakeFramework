"""Shared fixtures: a synthetic N64 tree and a synthetic PS2 tree, each with its dump made in memory."""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import synth

FAKECC = Path(__file__).resolve().parent / "fakecc.py"
README = """# Synthetic

A tree the tests build.

<!-- progress -->
<!-- /progress -->
"""

N64_CODE_BASE = 0x80000400
N64_DATA_BASE = 0x80000450


@dataclass
class Tree:
    root: Path
    dump: Path
    digest: str


def n64_code() -> bytes:
    words = [*synth.caller(0x80000420), *synth.leaf(1), 0, *synth.leaf(2), 0, *synth.leaf(3), 0]
    return synth.pack(words, little=False)


def psyq_fragment() -> bytes:
    return b"".join(
        [
            synth.sym_file_record(0x80000430, "src/game/enemy.c"),
            synth.sym_function(0x80000430, "src/game/enemy.c", "EnemyThink"),
            synth.sym_function_end(0x8000043C),
        ]
    )


def n64_data() -> bytes:
    strings = [
        b"src/game/player.c\0",
        b"assert failed: src/game/enemy.c:42\0",
        b"PlayerUpdate: bad state %d\n\0",
        b"libultra version 2.0\0",
    ]
    body = bytearray()
    for s in strings:
        body += s
        body += bytes(-len(body) % 4)
    body += bytes(8) + psyq_fragment()
    body += bytes(-len(body) % 16)
    return bytes(body)


def n64_rom() -> bytes:
    return synth.n64_rom(n64_code(), n64_data(), entry=N64_CODE_BASE)


def toolchain_lines(family: str) -> list[str]:
    return ["[toolchain]", f'family = "{family}"', f'cc = ["{sys.executable}", "{FAKECC}"]', ""]


@pytest.fixture
def n64_tree(tmp_path: Path) -> Tree:
    root = tmp_path / "n64"
    rom = n64_rom()
    (root / "roms").mkdir(parents=True)
    dump = root / "roms" / "us.z64"
    dump.write_bytes(rom)
    digest = hashlib.sha1(rom).hexdigest()
    lines = [
        "[project]",
        'name = "Synthetic64"',
        'plugin = "n64"',
        "",
        *toolchain_lines("gcc"),
        "[scheme]",
        'functions = "PascalCase"',
        'files = "snake_case"',
        'types = "PascalCase"',
        "",
        "[[version]]",
        'name = "us"',
        'dump = "roms/us.z64"',
        f'hash = "{digest}"',
        "[[version.segment]]",
        'name = "main"',
        "rom = 0x1000",
        "end = 0x1050",
        f"vram = 0x{N64_CODE_BASE:08x}",
        "[[version.segment]]",
        'name = "rodata"',
        "rom = 0x1050",
        f"end = 0x{len(rom):x}",
        f"vram = 0x{N64_DATA_BASE:08x}",
        "code = false",
    ]
    (root / "cakeunbake.toml").write_text("\n".join(lines) + "\n")
    (root / "README.md").write_text(README)
    return Tree(root, dump, digest)


PS2_TEXT = 0x00100000
PS2_RODATA = 0x00100100
PS2_DATA = 0x00100200
PS2_BSS = 0x00100300


def ps2_text() -> bytes:
    hi, lo = synth.hi_lo(PS2_RODATA)
    words = synth.caller(PS2_TEXT + 0x20)
    words += [synth.lui(2, hi), synth.addiu(4, 2, lo), synth.JR_RA, synth.NOP]
    words += [*synth.leaf(5), 0]
    return synth.pack(words, little=True)


def ps2_elf() -> bytes:
    rodata = b"Hello\0\0\0" + b"assert: src/main.c:12\0" + b"GameInit: start %d\n\0"
    rodata += bytes(-len(rodata) % 16)
    data = synth.pack([0x11111111, 0x22222222, 0, 0], little=True)
    files = [
        {
            "name": "src/main.c",
            "procs": [("main", PS2_TEXT, 0x20), ("GameInit", PS2_TEXT + 0x20, 0x10)],
            "data": [("gCounter", PS2_DATA, 2)],
        },
        {"name": "../sce/libgraph.c", "procs": [("sceGsSync", PS2_TEXT + 0x30, 0x0C)], "data": []},
    ]

    def spec(mdebug: bytes) -> synth.ElfSpec:
        A, X, W = synth.SHF_ALLOC, synth.SHF_EXEC, synth.SHF_WRITE
        return synth.ElfSpec(
            little=True,
            entry=PS2_TEXT,
            sections=[
                synth.Sec(".text", flags=A | X, addr=PS2_TEXT, data=ps2_text(), align=128),
                synth.Sec(".rodata", flags=A, addr=PS2_RODATA, data=rodata, align=256),
                synth.Sec(".data", flags=A | W, addr=PS2_DATA, data=data, align=256),
                synth.Sec(".bss", type=8, flags=A | W, addr=PS2_BSS, size=0x10, align=16),
                synth.Sec(".comment", data=b"GCC: (GNU) 2.9-ee-991111\0", align=1),
                synth.Sec(".mdebug", type=0x70000005, data=mdebug, align=4),
            ],
            symbols=[
                synth.Sym("main.c", 0, 0, 0, 4, "ABS"),
                synth.Sym("main", PS2_TEXT, 0x20, 1, 2, ".text"),
                synth.Sym("GameInit", PS2_TEXT + 0x20, 0x10, 1, 2, ".text"),
                synth.Sym("gCounter", PS2_DATA, 4, 1, 1, ".data"),
                synth.Sym("libgraph.c", 0, 0, 0, 4, "ABS"),
                synth.Sym("sceGsSync", PS2_TEXT + 0x30, 0x0C, 1, 2, ".text"),
            ],
        )

    first = synth.build_elf(spec(synth.mdebug(True, files, 0)))
    from cakeunbake.binary.elf import Elf

    base = next(s.offset for s in Elf.parse(first).sections if s.name == ".mdebug")
    return synth.build_elf(spec(synth.mdebug(True, files, base)))


@pytest.fixture
def ps2_tree(tmp_path: Path) -> Tree:
    root = tmp_path / "ps2"
    elf = ps2_elf()
    conf = b"BOOT2 = cdrom0:\\SLUS_000.01;1\r\nVER = 1.00\r\nVMODE = NTSC\r\n"
    disc = synth.iso({"SYSTEM.CNF": conf, "SLUS_000.01": elf})
    (root / "roms").mkdir(parents=True)
    dump = root / "roms" / "disc.iso"
    dump.write_bytes(disc)
    digest = hashlib.sha256(elf).hexdigest()
    lines = [
        "[project]",
        'name = "Synthetic2"',
        'plugin = "ps2"',
        "",
        *toolchain_lines("ee-gcc"),
        "[scheme]",
        'functions = "PascalCase"',
        'files = "snake_case"',
        "",
        "[[version]]",
        'name = "us"',
        'dump = "roms/disc.iso"',
        f'hash = "{digest}"',
        'country = "North America"',
        'release = "1.00"',
    ]
    (root / "cakeunbake.toml").write_text("\n".join(lines) + "\n")
    (root / "README.md").write_text(README)
    return Tree(root, dump, digest)
