"""The PS2 plugin end to end on a synthetic disc: dig, map, split, build with data placement, verify, report."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import synth
from conftest import PS2_RODATA, PS2_TEXT, Tree, ps2_elf

from cakeunbake import tsv
from cakeunbake.cli import main
from cakeunbake.plugin import PluginError
from cakeunbake.plugins.ps2 import plugin as ps2
from cakeunbake.project import Version

MAIN_C = """#include "main.h"

// fakecc: func main 27BDFFE8 AFBF0014 0C000000 00000000 8FBF0014 27BD0018 03E00008 00000000
// fakecc: reloc main 8 R_MIPS_26 GameInit
int main(void) {
    GameInit();
    return 0;
}

// fakecc: func GameInit 3C020000 24440000 03E00008 00000000
// fakecc: reloc GameInit 0 R_MIPS_HI16 section:.rodata
// fakecc: reloc GameInit 4 R_MIPS_LO16 section:.rodata
// fakecc: section .rodata 48656c6c6f000000
void GameInit(void) {
    Print("Hello");
}
"""
MAIN_H = """#ifndef MAIN_H
#define MAIN_H

void GameInit(void);

#endif
"""


def run(tree: Tree, *argv: str) -> int:
    return main(["--project", str(tree.root), *argv])


def test_unpack_a_disc_and_a_lone_program(ps2_tree: Tree) -> None:
    program = ps2.unpack(ps2_tree.dump.read_bytes(), Version("us", ps2_tree.dump))
    assert program.name == "SLUS_000.01"
    assert {p for p, _, _ in program.container} == {"SYSTEM.CNF", "SLUS_000.01"}
    assert [r.name for r in program.code_regions()] == [".text"]
    assert program.read(PS2_TEXT, 4) == bytes.fromhex("E8FFBD27")
    lone = ps2.unpack(ps2_elf(), Version("us", Path("x")))
    assert lone.data == program.data
    with pytest.raises(PluginError):
        ps2.unpack(bytes(40000), Version("us", Path("x")))
    big = synth.build_elf(synth.ElfSpec(little=False, sections=[synth.Sec(".text", flags=6, data=bytes(8))]))
    with pytest.raises(PluginError):
        ps2.unpack(big, Version("us", Path("x")))


def test_boot_line_is_required() -> None:
    disc = synth.iso({"SYSTEM.CNF": b"VMODE = NTSC\r\n", "A.ELF": ps2_elf()})
    with pytest.raises(PluginError, match="BOOT2"):
        ps2.unpack(disc, Version("us", Path("x")))
    named = ps2.unpack(disc, Version("us", Path("x"), program="A.ELF"))
    assert named.name == "A.ELF"


def test_sdk_libraries() -> None:
    assert ps2.library_of_name("sceGsSync") == "lib/sce"
    assert ps2.library_of_name("__divdi3") == "lib/gcc"
    assert ps2.library_of_name("GameInit") is None
    assert ps2.library_of_path("../sce/libgraph.c") == "lib/sce/libgraph.c"
    assert ps2.library_of_path("/usr/src/newlib/libc/string/memcpy.c") == "lib/newlib/libc/string/memcpy.c"
    assert ps2.hash_algorithm == "sha256" and ps2.abi.little


def test_ps2_end_to_end(ps2_tree: Tree) -> None:
    root = ps2_tree.root
    assert run(ps2_tree, "dig") == 0
    finds = tsv.read(root / ".cakeunbake" / "dig" / "us" / "table1-finds.tsv")
    assert any(f["kind"] == "container file" and f["name"] == "SYSTEM.CNF" for f in finds)
    assert run(ps2_tree, "map") == 0
    units = [u for u in tsv.read(root / "versions" / "us" / "units.tsv") if u["kind"] == "code"]
    assert [(u["path"], u["start"], u["end"]) for u in units] == [
        ("main.c", "0x00100000", "0x00100030"),
        ("lib/sce/libgraph.c", "0x00100030", "0x00100040"),
    ]
    symbols = {s["name"]: s for s in tsv.read(root / "versions" / "us" / "symbols.tsv")}
    assert symbols["GameInit"]["size"] == "16" and symbols["GameInit"]["unit"] == "main.c"
    assert symbols["gCounter"]["kind"] == "data"

    (root / "src").mkdir()
    (root / "include").mkdir()
    (root / "src" / "main.c").write_text(MAIN_C)
    (root / "include" / "main.h").write_text(MAIN_H)
    for step in ("split", "build", "verify", "report"):
        assert run(ps2_tree, step) == 0, step
    states = {f["name"]: f["state"] for f in tsv.read(root / "build" / "us" / "functions.tsv")}
    assert states == {"main": "exact", "GameInit": "exact", "sceGsSync": "unmatched"}
    assert json.loads((root / "build" / "us" / "data-exact.json").read_text()) == [[PS2_RODATA, PS2_RODATA + 8]]
    assert (root / "build" / "us" / "SLUS_000.01").read_bytes() == ps2_elf()
    entry = json.loads((root / "progress.json").read_text())["versions"][0]
    assert entry["functions"]["exact"] == 2 and entry["data"]["exact"] == 8
    assert entry["hash"] == {
        "algorithm": "sha256",
        "expected": ps2_tree.digest,
        "built": ps2_tree.digest,
        "match": True,
    }
    assert run(ps2_tree, "lint") == 0


def test_a_wrong_rodata_counts_no_data(ps2_tree: Tree) -> None:
    root = ps2_tree.root
    for step in ("dig", "map", "split"):
        assert run(ps2_tree, step) == 0
    (root / "src").mkdir()
    (root / "src" / "main.c").write_text(MAIN_C.replace("48656c6c6f000000", "576f726c64000000"))
    assert run(ps2_tree, "build") == 0
    assert run(ps2_tree, "verify") == 0
    states = {f["name"]: f["state"] for f in tsv.read(root / "build" / "us" / "functions.tsv")}
    assert states["GameInit"] == "exact"
    assert json.loads((root / "build" / "us" / "data-exact.json").read_text()) == []


def test_unresolved_references_never_count_exact(ps2_tree: Tree) -> None:
    root = ps2_tree.root
    for step in ("dig", "map", "split"):
        assert run(ps2_tree, step) == 0
    (root / "src").mkdir()
    (root / "src" / "main.c").write_text(MAIN_C.replace("R_MIPS_26 GameInit", "R_MIPS_26 NoSuchThing"))
    assert run(ps2_tree, "build") == 0
    rows = {f["name"]: f for f in tsv.read(root / "build" / "us" / "functions.tsv")}
    assert rows["main"]["state"] == "fuzzy" and rows["main"]["reason"] == "bytes differ; unresolved NoSuchThing"
    assert run(ps2_tree, "verify") == 0
