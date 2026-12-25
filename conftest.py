"""Shared fixtures: a synthetic N64 tree and a synthetic PS2 tree, each with its dump made in memory."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
import synth

from cakeunbake import tsv
from cakeunbake.cli import main
from cakeunbake.phase1.model import FUNCTION_COLUMNS, Symbol, Unit, write_symbols, write_units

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


PLAYER_C = """#include "game/player.h"

// func PlayerUpdate 27BDFFE8 AFBF0014 0C000000 00000000 8FBF0014 27BD0018 03E00008 00000000
// reloc PlayerUpdate 8 R_MIPS_26 PlayerHelper
/**
 * Updates the player once per frame.
 */
void PlayerUpdate(void) {
    PlayerHelper();
}

// func PlayerHelper 24020007 03E00008 00000000
/**
 * Gives the helper value of the player.
 * @return the helper value
 */
s32 PlayerHelper(void) {
    return 7;
}
"""
PLAYER_H = """#ifndef GAME_PLAYER_H
#define GAME_PLAYER_H

void PlayerUpdate(void);
s32 PlayerHelper(void);

#endif
"""
MAIN_C = """#include "main.h"

// fakecc: func main 27BDFFE8 AFBF0014 0C000000 00000000 8FBF0014 27BD0018 03E00008 00000000
// fakecc: reloc main 8 R_MIPS_26 GameInit
/**
 * Starts the game.
 * @return the exit status
 */
int main(void) {
    GameInit();
    return 0;
}

// fakecc: func GameInit 3C020000 24440000 03E00008 00000000
// fakecc: reloc GameInit 0 R_MIPS_HI16 section:.rodata
// fakecc: reloc GameInit 4 R_MIPS_LO16 section:.rodata
// fakecc: section .rodata 48656c6c6f000000
/**
 * Prints the greeting.
 */
void GameInit(void) {
    Print("Hello");
}
"""
MAIN_H = """#ifndef MAIN_H
#define MAIN_H

typedef int GameStatus;

void GameInit(void);

#endif
"""


def run(tree: Tree, *argv: str) -> int:
    """The `cakeunbake` command on one synthetic tree."""
    return main(["--project", str(tree.root), *argv])


def n64_code() -> bytes:
    words = [*synth.caller(0x80000420), *synth.leaf(1), 0, *synth.leaf(2), 0, *synth.leaf(3), 0]
    return synth.pack(words, little=False)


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
    body += bytes(8)
    body += bytes(-len(body) % 16)
    return bytes(body)


def n64_rom() -> bytes:
    return synth.n64_rom(n64_code(), n64_data(), entry=N64_CODE_BASE)


def toolchain_lines(family: str) -> list[str]:
    return ["[toolchain]", f'family = "{family}"', 'cc = ["cc"]', ""]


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
        'console = "n64"',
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
        'image = "us.z64"',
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
        'console = "ps2"',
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


# What a tree's own map and build leave behind: the tests write these files, the framework only reads them.


def seed_n64_map(tree: Tree) -> None:
    """versions/us/units.tsv and symbols.tsv of the synthetic cartridge: one unmapped code unit and three regions."""
    folder = tree.root / "versions" / "us"
    folder.mkdir(parents=True, exist_ok=True)
    data_end = N64_DATA_BASE + len(n64_rom()) - 0x1050
    write_units(
        folder,
        [
            Unit("unmapped/main_80000400.s", "main", 0x80000400, 0x80000450, "code"),
            Unit("data/header.s", "header", 0xB0000000, 0xB0000040, "data"),
            Unit("data/boot.s", "boot", 0xA4000040, 0xA4001000, "data"),
            Unit("data/rodata.s", "rodata", N64_DATA_BASE, data_end, "data"),
        ],
    )
    unit = "unmapped/main_80000400.s"
    write_symbols(
        folder,
        [
            Symbol("func_80000400", 0x80000400, 32, "func", unit),
            Symbol("func_80000420", 0x80000420, 12, "func", unit),
            Symbol("EnemyThink", 0x80000430, 12, "func", unit),
            Symbol("func_80000440", 0x80000440, 12, "func", unit),
        ],
    )


def seed_ps2_map(tree: Tree) -> None:
    folder = tree.root / "versions" / "us"
    folder.mkdir(parents=True, exist_ok=True)
    write_units(
        folder,
        [
            Unit("main.c", ".text", PS2_TEXT, PS2_TEXT + 0x30, "code"),
            Unit("lib/sce/libgraph.c", ".text", PS2_TEXT + 0x30, PS2_TEXT + 0x40, "code"),
            Unit("data/rodata.s", ".rodata", PS2_RODATA, PS2_RODATA + 0x40, "data"),
            Unit("data/data.s", ".data", PS2_DATA, PS2_DATA + 0x10, "data"),
        ],
    )
    write_symbols(
        folder,
        [
            Symbol("main", PS2_TEXT, 32, "func", "main.c"),
            Symbol("GameInit", PS2_TEXT + 0x20, 16, "func", "main.c"),
            Symbol("sceGsSync", PS2_TEXT + 0x30, 12, "func", "lib/sce/libgraph.c"),
            Symbol("gCounter", PS2_DATA, 16, "data", "data/data.s"),
        ],
    )


Row = tuple[str, int, int, str, str, float, str]


def seed_build(tree: Tree, image_name: str, image: bytes, rows: list[Row], data_exact: list[list[int]]) -> None:
    """build/us/<image>, functions.tsv and data-exact.json as a tree's own build writes them."""
    folder = tree.root / "build" / "us"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / image_name).write_bytes(image)
    tsv.write(
        folder / "functions.tsv",
        FUNCTION_COLUMNS,
        [(n, f"0x{a:08x}", size, unit, state, f"{score:.3f}", src, "") for n, a, size, unit, state, score, src in rows],
    )
    (folder / "data-exact.json").write_text(json.dumps(data_exact) + "\n", encoding="utf-8")


N64_UNMATCHED: list[Row] = [
    ("func_80000400", 0x80000400, 32, "unmapped/main_80000400.s", "unmatched", 0.0, ""),
    ("func_80000420", 0x80000420, 12, "unmapped/main_80000400.s", "unmatched", 0.0, ""),
    ("EnemyThink", 0x80000430, 12, "unmapped/main_80000400.s", "unmatched", 0.0, ""),
    ("func_80000440", 0x80000440, 12, "unmapped/main_80000400.s", "unmatched", 0.0, ""),
]
PS2_ROWS: list[Row] = [
    ("main", PS2_TEXT, 32, "main.c", "exact", 1.0, "src/main.c"),
    ("GameInit", PS2_TEXT + 0x20, 16, "main.c", "exact", 1.0, "src/main.c"),
    ("sceGsSync", PS2_TEXT + 0x30, 12, "lib/sce/libgraph.c", "unmatched", 0.0, ""),
]


def seed_n64_build(tree: Tree, rows: list[Row] | None = None) -> None:
    seed_build(tree, "us.z64", n64_rom(), rows or N64_UNMATCHED, [])


def seed_ps2_build(tree: Tree) -> None:
    seed_build(tree, "SLUS_000.01", ps2_elf(), PS2_ROWS, [[PS2_RODATA, PS2_RODATA + 8]])


PROOF_SCRIPT = """import sys
from pathlib import Path

source, name = sys.argv[1], sys.argv[2]
data = bytearray(Path(source).read_bytes())
if "BadName" in Path("versions/us/symbols.tsv").read_text():
    data[0x1000] ^= 1
out = Path("build/us")
out.mkdir(parents=True, exist_ok=True)
(out / name).write_bytes(bytes(data))
(out / "functions.tsv").write_text(
    "name\\taddress\\tsize\\tunit\\tstate\\tscore\\tsource\\treason\\n"
    "func_80000400\\t0x80000400\\t32\\tgame/player.c\\texact\\t1.000\\tsrc/game/player.c\\t\\n"
)
(out / "data-exact.json").write_text("[]\\n")
with Path("build/own-build.log").open("a") as log:
    log.write("built\\n")
"""


def seed_proof(tree: Tree) -> None:
    """A `[proof] command` that writes the cartridge back, but a wrong image once a symbol is named BadName."""
    tools = tree.root / "tools"
    tools.mkdir(exist_ok=True)
    (tools / "own_build.py").write_text(PROOF_SCRIPT)
    with open(tree.root / "cakeunbake.toml", "a") as handle:
        handle.write(f'\n[proof]\ncommand = ["{sys.executable}", "tools/own_build.py", "{tree.dump}", "us.z64"]\n')
