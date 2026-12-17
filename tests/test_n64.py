"""The N64 plugin end to end on a synthetic cartridge: dig, proposal, map, split, build, verify, recipe, report."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import synth
from conftest import Tree, n64_rom

from cakeunbake import tsv
from cakeunbake.cli import main
from cakeunbake.plugin import PluginError
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.plugins.n64 import to_z64
from cakeunbake.project import Segment, Version

PLAYER_C = """#include "game/player.h"

// fakecc: func PlayerUpdate 27BDFFE8 AFBF0014 0C000000 00000000 8FBF0014 27BD0018 03E00008 00000000
// fakecc: reloc PlayerUpdate 8 R_MIPS_26 PlayerHelper
void PlayerUpdate(void) {
    PlayerHelper();
}

// fakecc: func PlayerHelper 24020007 03E00008 00000000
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


def run(tree: Tree, *argv: str) -> int:
    return main(["--project", str(tree.root), *argv])


def test_rom_orders_turn_into_z64() -> None:
    rom = n64_rom()
    assert to_z64(rom) == (rom, "z64")
    assert to_z64(synth.swap_v64(rom)) == (rom, "v64")
    assert to_z64(synth.swap_n64(rom)) == (rom, "n64")
    with pytest.raises(PluginError):
        to_z64(bytes(0x2000))
    with pytest.raises(PluginError):
        to_z64(b"short")


def test_unpack_reads_the_header_and_segments() -> None:
    rom = n64_rom()
    program = n64.unpack(rom, Version("us", Path("x"), segments=(Segment("main", 0x1000, 0x1050, 0x80000400),)))
    facts = dict(program.facts)
    assert facts["title"] == "SYNTHETIC TEST" and facts["game code"] == "NSYE" and facts["order"] == "z64"
    assert [r.name for r in program.regions] == ["header", "boot", "main"]
    assert program.read(0x80000400, 4) == bytes.fromhex("27BDFFE8")
    default = n64.unpack(rom, Version("us", Path("x")))
    assert default.regions[-1].name == "main" and default.regions[-1].vaddr == 0x80000400
    with pytest.raises(PluginError):
        n64.unpack(rom, Version("us", Path("x"), segments=(Segment("bad", 0x1000, 0x900000, 0),)))


def test_sdk_names_and_paths() -> None:
    assert n64.library_of_name("osInitialize") == "lib/ultra"
    assert n64.library_of_name("alSynNew") == "lib/ultra"
    assert n64.library_of_name("allocPlayer") is None
    assert n64.library_of_path("libultra/io/pimgr.c") == "lib/ultra/io/pimgr.c"
    assert n64.hash_algorithm == "sha1" and not n64.abi.little


def test_n64_end_to_end(n64_tree: Tree) -> None:
    root = n64_tree.root
    assert run(n64_tree, "dig") == 0
    dig_dir = root / ".cakeunbake" / "dig" / "us"
    finds = tsv.read(dig_dir / "table1-finds.tsv")
    kinds = {(f["kind"], f["name"]) for f in finds}
    assert ("assert path", "src/game/enemy.c") in kinds
    assert ("printf label", "PlayerUpdate") in kinds
    assert ("procedure", "EnemyThink") in kinds
    assert ("header", "SYNTHETIC TEST") in kinds
    files = {f["path"]: f for f in tsv.read(dig_dir / "table2-files.tsv")}
    assert files["src/game/player.c"]["state"] == "open"
    assert "psyq_sym" in files["src/game/enemy.c"]["evidence"]

    assert run(n64_tree, "proposal") == 0
    assert 'functions = "PascalCase"' in (dig_dir / "scheme.toml").read_text()

    assert run(n64_tree, "map") == 0
    units = tsv.read(root / "versions" / "us" / "units.tsv")
    assert [u["path"] for u in units if u["kind"] == "code"] == ["unmapped/main_80000400.s"]
    symbols = {s["name"]: s for s in tsv.read(root / "versions" / "us" / "symbols.tsv") if s["kind"] == "func"}
    assert sorted(symbols) == ["EnemyThink", "func_80000400", "func_80000420", "func_80000440"]
    assert symbols["func_80000400"]["size"] == "32"

    assert run(n64_tree, "split") == 0
    assert (root / "asm" / "us" / "unmapped" / "main_80000400.s").is_file()
    assert run(n64_tree, "build") == 0
    assert run(n64_tree, "verify") == 0
    built = root / "build" / "us" / "us.z64"
    assert built.read_bytes() == n64_tree.dump.read_bytes()

    for argv in (
        ("name", "func_80000400", "PlayerUpdate"),
        ("name", "func_80000420", "PlayerHelper"),
        ("name", "func_80000440", "osInitialize"),
        ("move", "unmapped/main_80000400.s", "game/player.c"),
        ("split", "game/player.c", "0x80000430", "game/enemy.c"),
        ("split", "game/enemy.c", "0x80000440", "lib/ultra/os/initialize.c"),
    ):
        assert run(n64_tree, "recipe", *argv) == 0
    assert run(n64_tree, "recipe", "renameproof") == 0
    units = tsv.read(root / "versions" / "us" / "units.tsv")
    assert [u["path"] for u in units if u["kind"] == "code"] == [
        "game/player.c",
        "game/enemy.c",
        "lib/ultra/os/initialize.c",
    ]

    (root / "src" / "game").mkdir(parents=True)
    (root / "include" / "game").mkdir(parents=True)
    (root / "src" / "game" / "player.c").write_text(PLAYER_C)
    (root / "include" / "game" / "player.h").write_text(PLAYER_H)
    assert run(n64_tree, "build") == 0
    assert run(n64_tree, "verify") == 0
    assert built.read_bytes() == n64_tree.dump.read_bytes()
    states = {f["name"]: f for f in tsv.read(root / "build" / "us" / "functions.tsv")}
    assert states["PlayerUpdate"]["state"] == "exact"
    assert states["PlayerHelper"]["state"] == "fuzzy"
    assert states["PlayerHelper"]["reason"] == "bytes differ"
    assert 0.5 < float(states["PlayerHelper"]["score"]) < 1.0
    assert states["EnemyThink"]["state"] == "unmatched"

    assert run(n64_tree, "report") == 0
    progress = json.loads((root / "progress.json").read_text())
    assert progress["schema"] == 2
    entry = progress["carts"][0]
    assert entry["functions"] == {"matched": 2, "exact": 1, "fuzzy": 1, "total": 4}
    assert entry["code"]["exact"] == 32 and entry["hash"]["match"] is True
    assert entry["hash"]["algorithm"] == "sha1" and entry["hash"]["expected"] == n64_tree.digest
    readme = (root / "README.md").read_text()
    assert "<!-- progress -->" in readme
    assert "functions [█████▒▒▒▒▒░░░░░░░░░░]  25.00% (~50.00%)  1 of 4" in readme
    assert f"us (NSYE, North America). SHA256 `{entry['sha256']}`" in readme
    assert '<img src="docs/overview-us.svg" width="720">' in readme
    assert not any(line.lstrip().startswith("|") for line in readme.splitlines())
    assert (root / "docs" / "overview-us.svg").read_text().startswith("<svg")
    doc = json.loads((root / "docs" / "map-us.json").read_text())
    assert [f[0] for f in doc["fns"]] == ["PlayerUpdate", "PlayerHelper", "EnemyThink", "osInitialize"]
    assert doc["fns"][0][3:] == [100.0, "src/game/player.c", 5]

    assert run(n64_tree, "lint") == 0
    assert run(n64_tree, "phase") == 0
    assert run(n64_tree, "phase", "--require", "0") == 0
    assert run(n64_tree, "phase", "--require", "1") == 1


def test_a_v64_dump_rebuilds_to_the_z64_hash(n64_tree: Tree) -> None:
    n64_tree.dump.write_bytes(synth.swap_v64(n64_rom()))
    for step in ("map", "split", "build", "verify"):
        assert run(n64_tree, step) == 0
    assert (n64_tree.root / "build" / "us" / "us.z64").read_bytes() == n64_rom()
