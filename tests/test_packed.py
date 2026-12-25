"""Program code and data the cartridge holds only inside an RNC block: unpacked, counted as code or data, with the
block's own bytes credited as ROM bytes."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
import synth
from conftest import N64_CODE_BASE, N64_DATA_BASE, Row, Tree, n64_code, n64_data, n64_rom, seed_n64_build, seed_n64_map
from test_linked import GAME, go, link, link_map
from test_n64 import run as run_n64

from cakeunbake.codecs import rnc
from cakeunbake.phase1.coverage import data_coverage
from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.model import Unit
from cakeunbake.phase1.report import Measured, measure, readme_block, write_reports
from cakeunbake.plugin import PluginError
from cakeunbake.plugins.n64 import COUNTRIES
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load

TEXT = b"code ahead of the data" * 4
DATA = bytes(range(64)) * 4
BLOCK = rnc.pack(TEXT + DATA, method=2, window=0x1000)
RNC_AT = len(n64_rom())
VRAM = 0x80200000
CODE_VRAM = 0x80300000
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
    assert cart["blobs"]["total"] == plain.cart["blobs"]["total"]
    credit = len(BLOCK) * 0x40 // len(DATA)
    assert cart["packed_rom"] == {"exact": credit, "fuzzy": 0, "total": len(BLOCK)}
    block = readme_block(load(n64_tree.root), n64, [cart])
    assert f"{4096 + credit:,} of {cart['rom_size']:,} bytes" in block


def test_data_units_must_cover_the_packed_segment(n64_tree: Tree) -> None:
    declare(n64_tree)
    program = load_program(n64, load(n64_tree.root).versions[0])
    bare = dataclasses.replace(program, packed=[])
    short = data_coverage([], [], bare, True)
    full = data_coverage([Unit("data/main_data.s", "main_data", VRAM, VRAM + len(DATA), "data")], [], program, True)
    assert short.total is not None and full.total == short.total + len(DATA)
    assert full.mapped == len(DATA)


@pytest.mark.parametrize(
    "changes",
    [{"code": None}, {"code": "1"}, {"code": '"true"'}, {"at": None}, {"rom": "0x1000"}, {"size": "0"}, {"at": "-1"}],
)
def test_a_segment_with_wrong_keys_is_refused(n64_tree: Tree, changes: dict[str, str | None]) -> None:
    declare(n64_tree, **changes)
    with pytest.raises(ProjectError, match=r"an rnc segment"):
        load(n64_tree.root)


@pytest.mark.parametrize(
    ("block", "changes", "message"),
    [
        (BLOCK[:-1], {}, "packed bytes are cut short"),
        (BLOCK[:-1] + bytes([BLOCK[-1] ^ 1]), {}, "CRC of the packed bytes differs"),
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


def test_the_stream_size_is_the_header_and_the_packed_bytes() -> None:
    assert rnc.stream_size(BLOCK + b"trailing") == len(BLOCK)
    for bad, message in (
        (BLOCK[:4], "no room for a header"),
        (b"XXX" + BLOCK[3:], "no stream header"),
        (BLOCK[:3] + b"\x09" + BLOCK[4:], "no stream header"),
        (BLOCK[:-1], "cut short"),
    ):
        with pytest.raises(rnc.RncError, match=message):
            rnc.stream_size(bad)


@pytest.mark.parametrize("letter", ["X", "Y"])
def test_the_other_european_country_codes_name_europe(letter: str) -> None:
    assert COUNTRIES[letter] == "Europe"


def declare_code_and_data(tree: Tree) -> None:
    """One block that holds compressed code ahead of compressed data."""
    declare(tree)
    keys = {**KEYS, "name": '"main_code"', "at": "0", "size": str(len(TEXT)), "vram": hex(CODE_VRAM), "code": "true"}
    with (tree.root / "cakeunbake.toml").open("a", encoding="utf-8") as handle:
        handle.write("\n[[version.segment]]\n" + "".join(f"{k} = {v}\n" for k, v in keys.items()))


def rows(packed_state: str) -> list[Row]:
    unit = "unmapped/main_80000400.s"
    rom = [
        (f"f{at:x}", at, size, unit, "exact", 1.0, "")
        for at, size in ((0x80000400, 32), (0x80000420, 16), (0x80000430, 16), (0x80000440, 16))
    ]
    score = {"exact": 1.0, "fuzzy": 0.5, "unmatched": 0.0}[packed_state]
    return [*rom, ("Packed", CODE_VRAM, len(TEXT), unit, packed_state, score, "")]


def measure_with(tree: Tree, functions: list[Row], exact: list[list[int]]) -> Measured:
    assert run_n64(tree, "dig") == 0
    seed_n64_map(tree)
    seed_n64_build(tree, functions)
    project = load(tree.root)
    (project.build / "us" / "data-exact.json").write_text(json.dumps(exact))
    return measure(project, n64, project.versions[0], load_program(n64, project.versions[0]))


ALL_DATA = [[N64_DATA_BASE, N64_DATA_BASE + len(n64_rom()) - 0x1050], [VRAM, VRAM + len(DATA)]]


def test_a_block_of_code_and_data_that_all_match_is_the_whole_rom(n64_tree: Tree) -> None:
    declare_code_and_data(n64_tree)
    got = measure_with(n64_tree, rows("exact"), ALL_DATA)
    cart = got.cart
    size = len(n64_rom()) + len(BLOCK)
    assert load_program(n64, load(n64_tree.root).versions[0]).packed_spans == [(RNC_AT, RNC_AT + len(BLOCK))]
    assert cart["rom_size"] == size
    assert cart["code"]["total"] == 0x50 + len(TEXT)
    assert cart["code"]["packed"] == {"exact": len(TEXT), "fuzzy": 0, "total": len(TEXT)}
    assert cart["data"]["packed"] == {"exact": len(DATA), "total": len(DATA)}
    assert cart["packed_rom"] == {"exact": len(BLOCK), "fuzzy": 0, "total": len(BLOCK)}
    assert cart["blobs"]["total"] == 0
    project = load(n64_tree.root)
    block = readme_block(project, n64, [cart])
    assert f"100.00%  {size:,} of {size:,} bytes" in block


def test_a_fuzzy_packed_function_credits_its_share_of_the_block(n64_tree: Tree) -> None:
    declare_code_and_data(n64_tree)
    got = measure_with(n64_tree, rows("fuzzy"), [[VRAM, VRAM + len(DATA)]])
    unpacked = len(TEXT) + len(DATA)
    credit = len(BLOCK) * len(DATA) // unpacked
    assert got.cart["code"]["packed"] == {"exact": 0, "fuzzy": len(TEXT), "total": len(TEXT)}
    assert got.cart["packed_rom"] == {"exact": credit, "fuzzy": len(BLOCK) - credit, "total": len(BLOCK)}
    write_reports(load(n64_tree.root), n64, [got])
    assert (n64_tree.root / "docs" / "Artifacts" / "map-us.json").is_file()


def test_functions_past_the_code_bytes_stop_the_report(n64_tree: Tree) -> None:
    big = [("Big", 0x80000400, 0x100, "unmapped/main_80000400.s", "unmatched", 0.0, "")]
    with pytest.raises(ProjectError, match="functions take 256 of 80 code bytes"):
        measure_with(n64_tree, big, [])


def test_more_exact_data_than_data_stops_the_report(n64_tree: Tree) -> None:
    with pytest.raises(ProjectError, match="data bytes are exact"):
        measure_with(n64_tree, rows("exact")[:4], [[N64_DATA_BASE, N64_DATA_BASE + 0x10000]])


def test_a_block_inside_a_declared_segment_stops_the_report(n64_tree: Tree) -> None:
    declare(n64_tree)
    path = n64_tree.root / "cakeunbake.toml"
    end = f"end = 0x{len(n64_rom()):x}"
    path.write_text(path.read_text().replace(end, f"end = 0x{len(n64_rom()) + len(BLOCK):x}"))
    with pytest.raises(ProjectError, match="the parts take"):
        measure_with(n64_tree, rows("exact")[:4], [])


@pytest.mark.parametrize(("built", "state"), [(TEXT, "exact"), (bytes(len(TEXT)), "unmatched")])
def test_a_linked_packed_function_counts_only_when_its_bytes_match(n64_tree: Tree, built: bytes, state: str) -> None:
    declare_code_and_data(n64_tree)
    link(n64_tree, image=n64_tree.dump.read_bytes())
    folder = n64_tree.root / "build" / "us"
    flags = synth.SHF_ALLOC | synth.SHF_EXEC
    sections = [
        synth.Sec(".text", flags=flags, addr=N64_CODE_BASE, data=n64_code()),
        synth.Sec(".text2", flags=flags, addr=CODE_VRAM, data=built),
    ]
    symbols = [synth.Sym("Packed", CODE_VRAM, len(TEXT), 1, 2, ".text2")]
    spec = synth.ElfSpec(little=False, entry=N64_CODE_BASE, sections=sections, symbols=symbols)
    (folder / "game.elf").write_bytes(synth.build_elf(spec))
    line = f" .text          0x{CODE_VRAM:016x}     0x{len(TEXT):x} {GAME}\n"
    (folder / "game.map").write_text(link_map() + line)
    assert go(n64_tree, "linked") == 0
    table = (folder / "functions.tsv").read_text().splitlines()
    assert [x.split("\t")[4] for x in table if x.startswith("Packed\t")] == [state]
