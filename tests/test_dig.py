from __future__ import annotations

from pathlib import Path

import pytest
import synth
from conftest import ps2_elf

from cakeunbake import tsv
from cakeunbake.binary.elf import Elf
from cakeunbake.dig.base import Absent, DigInput
from cakeunbake.dig.mdebug import Mdebug, read_mdebug
from cakeunbake.dig.proposal import case_of, pick, write_proposal
from cakeunbake.dig.psyq import DecodeError, PsyqLnk, PsyqSym, lnk_records, parse_sym, scan
from cakeunbake.dig.run import dig
from cakeunbake.dig.stabs import Stabs
from cakeunbake.dig.strings import classify, runs
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.plugins.ps2 import plugin as ps2
from cakeunbake.program import Program, Region
from cakeunbake.project import Version


def ps2_program() -> Program:
    return ps2.unpack(ps2_elf(), Version("us", Path("unused"), program="SLUS_000.01"))


def test_strings_classes() -> None:
    assert classify("src/game/player.c") == "source path"
    assert classify("player.c") == "source file"
    assert classify("assert failed: src/game/enemy.c:42") == "assert path"
    assert classify("PlayerUpdate: bad state %d\n") == "printf label"
    assert classify("score %d") == "format"
    assert classify("GCC: (GNU) 2.9") == "version"
    assert classify("data/model.bin") == "asset name"
    assert classify("hello world") == "text"
    assert runs(b"ab\0abcd\0\x01xyzw") == [(3, "abcd")]


def test_mdebug_reads_little_and_big_endian() -> None:
    for little in (True, False):
        files = [{"name": "a.c", "procs": [("Alpha", 0x1000, 0x20)], "data": [("gBeta", 0x2000, 2)]}]
        record = synth.mdebug(little, files, 0)
        spec = synth.ElfSpec(little=little, sections=[synth.Sec(".mdebug", type=0x70000005, data=record)])
        first = Elf.parse(synth.build_elf(spec))
        section = first.section(".mdebug")
        assert section is not None
        spec.sections[0].data = synth.mdebug(little, files, section.offset)
        elf = Elf.parse(synth.build_elf(spec))
        found = read_mdebug(elf, section.offset)
        assert [(p.name, p.address, p.size, p.unit) for p in found.procedures] == [("Alpha", 0x1000, 0x20, "a.c")]
        assert found.units[0].code_start == 0x1000 and found.units[0].code_end == 0x1020
        assert any(f.name == "gBeta" and f.kind == "data symbol" for f in found.finds)


def test_stabs_units_and_functions() -> None:
    stab, strings = synth.stabs(True, [("vu/a.vsm", 0x100, [("MicroA", 0x100)]), ("vu/b.vsm", 0x140, [])], 0x180)
    spec = synth.ElfSpec(
        little=True, sections=[synth.Sec(".stab", data=stab), synth.Sec(".stabstr", type=3, data=strings)]
    )
    program = Program("p", b"", True, 0, [], elf=Elf.parse(synth.build_elf(spec)))
    found = Stabs().read(DigInput(ps2, program))
    assert [u.path for u in found.units] == ["vu/a.vsm", "vu/b.vsm"]
    assert found.units[0].code_end == 0x140
    assert found.procedures[0].name == "MicroA" and found.procedures[0].size == 0x40
    with pytest.raises(Absent):
        Stabs().read(DigInput(ps2, ps2_program()))


def test_psyq_sym_file_and_fragment_scan(tmp_path: Path) -> None:
    records = [
        synth.sym_symbol(0x80001000, "gWorld"),
        synth.sym_file_record(0x80000400, "src/a.c"),
        synth.sym_function(0x80000400, "src/a.c", "ThingA"),
        synth.sym_function_end(0x80000410),
        synth.sym_function(0x80000420, "src/a.c", "ThingB"),
        synth.sym_struct("Actor", [("pos", 12), ("hp", 4)]),
    ]
    data = synth.sym_file(records)
    rows = parse_sym(data)
    assert [r["kind"] for r in rows][:3] == ["symbol", "file", "function"]
    path = tmp_path / "game.sym"
    path.write_bytes(data)
    found = PsyqSym().read(DigInput(n64, sym=[path]))
    assert [(p.name, p.size) for p in found.procedures] == [("ThingA", 0x20), ("ThingB", 0xBE0)]
    assert any(f.kind == "type" and f.name == "Actor" for f in found.finds)
    assert found.units[0].path == "src/a.c"
    image = bytes(64) + b"".join(records[1:4]) + bytes(64)
    assert [r["name"] for r in scan(image) if r["kind"] == "function"] == ["ThingA"]
    with pytest.raises(DecodeError):
        parse_sym(b"XYZ" + bytes(8))


def test_psyq_lnk(tmp_path: Path) -> None:
    path = tmp_path / "a.obj"
    path.write_bytes(synth.lnk_object("C:\\game\\a.c", [("ThingA", 0), ("ThingB", 0x20)]))
    kinds = [k for k, _ in lnk_records(path.read_bytes())]
    assert kinds == ["section", "file", "xdef", "xdef", "code", "end"]
    found = PsyqLnk().read(DigInput(ps2, lnk=[path]))
    assert {f.name for f in found.finds if f.kind == "symbol"} == {"ThingA", "ThingB"}
    assert found.units[0].path == "C:\\game\\a.c" and found.units[0].state == "open"


def test_ps2_dig_writes_deterministic_tables(tmp_path: Path) -> None:
    given = DigInput(ps2, ps2_program())
    report = dig(given, tmp_path / "one")
    dig(given, tmp_path / "two")
    for name in ("table1-finds.tsv", "table2-files.tsv", "procedures.tsv", "strings.tsv", "symtab.tsv"):
        assert (tmp_path / "one" / name).read_bytes() == (tmp_path / "two" / name).read_bytes()
    files = tsv.read(tmp_path / "one" / "table2-files.tsv")
    paths = {f["path"]: f for f in files}
    assert paths["src/main.c"]["state"] == "confirmed"
    assert paths["src/main.c"]["code_start"] == "0x00100000" and paths["src/main.c"]["code_end"] == "0x00100030"
    assert "mdebug" in paths["src/main.c"]["evidence"] and "strings" in paths["src/main.c"]["evidence"]
    assert paths["../sce/libgraph.c"]["procedures"] == "1"
    finds = tsv.read(tmp_path / "one" / "table1-finds.tsv")
    kinds = {(f["kind"], f["name"]) for f in finds}
    assert ("printf label", "GameInit") in kinds
    assert ("assert path", "src/main.c") in kinds
    assert ("version", "GCC: (GNU) 2.9-ee-991111") in kinds
    assert all(f["id"].split("-")[0] in {"HDR", "SYM", "MDB", "STR"} for f in finds)
    assert any(line.startswith("stabs: skipped") for line in report)


def test_mdebug_absent_on_a_cartridge() -> None:
    program = Program("rom", bytes(16), False, 0, [Region("main", 0, 0, 16, True)])
    with pytest.raises(Absent):
        Mdebug().read(DigInput(n64, program))


def test_proposal_reads_the_scheme(tmp_path: Path) -> None:
    dig(DigInput(ps2, ps2_program()), tmp_path)
    lines = write_proposal(tmp_path, ps2)
    scheme = (tmp_path / "scheme.toml").read_text()
    assert 'functions = "PascalCase"' in scheme
    assert 'files = "lower"' in scheme
    assert any(line.startswith("lib/sce/libgraph.c ../sce/libgraph.c") for line in lines)
    assert "PRINTF LABELS (names a diagnostic print starts with)" in lines


def test_cases() -> None:
    assert case_of("PlayerUpdate") == "PascalCase"
    assert case_of("playerUpdate") == "camelCase"
    assert case_of("player_update") == "snake_case"
    assert case_of("Player_Update") == "Prefix_PascalCase"
    assert case_of("MAX_PLAYERS") == "UPPER_SNAKE"
    assert case_of("player") == "lower"
    from collections import Counter

    assert pick(Counter({"lower": 5, "snake_case": 1})) == "snake_case"
    assert pick(Counter({"lower": 2})) == "lower"
    assert pick(Counter()) == "any"
