"""Program data the cartridge holds only inside an RNC block: unpacked, counted as data, never as ROM bytes."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
import synth
from conftest import N64_CODE_BASE, Tree, n64_code, n64_data, n64_rom, seed_n64_build, seed_n64_map
from test_linked import go, link, link_map
from test_n64 import run as run_n64

from cakeunbake.codecs import rnc
from cakeunbake.phase1.coverage import data_coverage
from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.model import Unit
from cakeunbake.phase1.report import Measured, measure, readme_block
from cakeunbake.plugin import PluginError
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load

TEXT = b"code ahead of the data" * 4
DATA = bytes(range(64)) * 4
BLOCK = rnc.pack(TEXT + DATA, method=2, window=0x1000)
RNC_AT = len(n64_rom())
VRAM = 0x80200000
KEYS = {"name": '"main_data"', "rnc": hex(RNC_AT), "at": str(len(TEXT)), "size": str(len(DATA)), "vram": hex(VRAM)}


def declare(tree: Tree, block: bytes = BLOCK, **changes: str | None) -> None:
    """Put the block behind the cartridge and name its data segment in the project file."""
    rom = n64_rom() + block
    tree.dump.write_bytes(rom)
    keys = {**KEYS, "code": "false", **changes}
    segment = "".join(f"{k} = {v}\n" for k, v in keys.items() if v is not None)
    path = tree.root / "cakeunbake.toml"
    text = path.read_text(encoding="utf-8").replace(tree.digest, n64.digest(rom))
    tree.digest = n64.digest(rom)
    path.write_text(f"{text}\n[[version.segment]]\n{segment}", encoding="utf-8")


def measured(tree: Tree, exact: list[list[int]]) -> Measured:
    assert run_n64(tree, "dig") == 0
    seed_n64_map(tree)
    seed_n64_build(tree)
    project = load(tree.root)
    (project.build / "us" / "data-exact.json").write_text(json.dumps(exact))
    return measure(project, n64, project.versions[0], load_program(n64, project.versions[0]))


def test_the_segment_unpacks_and_reads_by_address(n64_tree: Tree) -> None:
    declare(n64_tree)
    program = load_program(n64, load(n64_tree.root).versions[0])
    assert [(p.region.name, p.region.vaddr, p.data) for p in program.packed] == [("main_data", VRAM, DATA)]
    assert program.read(VRAM + 4, 8) == DATA[4:12]
    assert program.offset_of(VRAM) is None
    assert "main_data" not in [r.name for r in program.regions]


def test_packed_data_counts_as_data_and_not_as_rom_bytes(n64_tree: Tree) -> None:
    plain = measured(n64_tree, [])
    declare(n64_tree)
    cart = measured(n64_tree, [[VRAM, VRAM + 0x40]]).cart
    assert cart["data"]["total"] == plain.cart["data"]["total"] + len(DATA)
    assert cart["data"]["exact"] == 0x40
    assert cart["data"]["packed"] == {"exact": 0x40, "total": len(DATA)}
    # The compressed block stays blob bytes of the ROM.
    assert cart["blobs"]["total"] == plain.cart["blobs"]["total"] + len(BLOCK)
    block = readme_block(load(n64_tree.root), n64, [cart])
    assert f"4,096 of {cart['rom_size']:,} bytes" in block


def test_data_units_must_cover_the_packed_segment(n64_tree: Tree) -> None:
    declare(n64_tree)
    program = load_program(n64, load(n64_tree.root).versions[0])
    bare = dataclasses.replace(program, packed=[])
    short = data_coverage([], [], bare, True)
    full = data_coverage([Unit("data/main_data.s", "main_data", VRAM, VRAM + len(DATA), "data")], [], program, True)
    assert short.total is not None and full.total == short.total + len(DATA)
    assert full.mapped == len(DATA)


@pytest.mark.parametrize(
    "changes", [{"code": None}, {"code": "true"}, {"at": None}, {"rom": "0x1000"}, {"size": "0"}, {"at": "-1"}]
)
def test_a_segment_with_wrong_keys_is_refused(n64_tree: Tree, changes: dict[str, str | None]) -> None:
    declare(n64_tree, **changes)
    with pytest.raises(ProjectError, match=r"an rnc segment"):
        load(n64_tree.root)


@pytest.mark.parametrize(
    ("block", "changes", "message"),
    [
        (BLOCK[:-1], {}, "cut short or their CRC differs"),
        (BLOCK, {"rnc": "0x1000"}, "there is no stream header"),
        (BLOCK, {"size": "0x10000"}, "lies outside the"),
        (BLOCK, {"vram": hex(N64_CODE_BASE)}, "loads over segment main"),
    ],
)
def test_a_block_that_cannot_hold_the_segment_stops(
    n64_tree: Tree, block: bytes, changes: dict[str, str], message: str
) -> None:
    declare(n64_tree, block, **changes)
    with pytest.raises(PluginError, match=message):
        load_program(n64, load(n64_tree.root).versions[0])


@pytest.mark.parametrize(("built", "exact"), [(DATA, len(DATA)), (bytes(len(DATA)), 0)])
def test_a_linked_packed_section_counts_only_when_its_bytes_match(
    n64_tree: Tree, built: bytes, exact: int, tmp_path: Path
) -> None:
    declare(n64_tree)
    link(n64_tree, image=n64_tree.dump.read_bytes())
    folder = n64_tree.root / "build" / "us"
    sections = [
        synth.Sec(".text", flags=synth.SHF_ALLOC | synth.SHF_EXEC, addr=N64_CODE_BASE, data=n64_code()),
        synth.Sec(".rodata", flags=synth.SHF_ALLOC, addr=0x80000450, data=n64_data()),
        synth.Sec(".data", flags=synth.SHF_ALLOC | synth.SHF_WRITE, addr=VRAM, data=built),
    ]
    spec = synth.ElfSpec(little=False, entry=N64_CODE_BASE, sections=sections, symbols=[])
    (folder / "game.elf").write_bytes(synth.build_elf(spec))
    main_data = f" .data          0x{VRAM:016x}     0x{len(DATA):x} build/us/src/game.c.o\n"
    (folder / "game.map").write_text(link_map() + main_data)
    assert go(n64_tree, "linked") == 0
    spans = json.loads((folder / "data-exact.json").read_text())
    assert sum(b - a for a, b in spans if a >= VRAM) == exact
