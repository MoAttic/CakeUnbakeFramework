"""The `cakeunbake n64` subcommands, each run through the command line."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import synth
from n64_objects import SYMBOLS, obj, section_of, tool

from cakeunbake.binary.elf import Elf
from cakeunbake.cli import main
from cakeunbake_n64 import sweep
from cakeunbake_n64.cli import PASSES


def run(*argv: str) -> int:
    return main(["n64", *argv])


def test_every_pass_is_a_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    for row in PASSES:
        with pytest.raises(SystemExit) as stop:
            run(row.name, "--help")
        assert stop.value.code == 0
    capsys.readouterr()
    assert len({row.name for row in PASSES}) == len(PASSES) == 13


def test_the_installed_command_runs_a_pass(tmp_path: Path) -> None:
    asm = tmp_path / "unit.s"
    asm.write_text("\tmfhi\t$2\n\tmult\t$3,$4\n")
    done = subprocess.run(
        [sys.executable, "-m", "cakeunbake", "n64", "hilo-hazard", str(asm)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert asm.read_text() == "\tmfhi\t$2\n\tnop\n\tnop\n\tmult\t$3,$4\n"


def test_cli_text_passes_rewrite_their_file(tmp_path: Path) -> None:
    asm = tmp_path / "unit.s"
    asm.write_text("\tmfhi\t$2\n\tmult\t$3,$4\n")
    assert run("hilo-hazard", str(asm)) == 0
    assert asm.read_text() == "\tmfhi\t$2\n\tnop\n\tnop\n\tmult\t$3,$4\n"
    asm.write_text(".data\n.align 3\n.word 1\n")
    assert run("strip-align", str(asm), "--start", "1", "--sections", "data") == 0
    assert asm.read_text() == ".data\n.4byte 1\n"
    asm.write_text(
        '.section .f,"ax",@progbits\nf:\n\tjr\t$31\n.section .rdata\nbig:\n\t.word 1\n\t.align 3\n\t.word 2\n'
    )
    out = tmp_path / "split.s"
    assert run("fsplit", str(asm), str(out), "--phase", "big:0") == 0
    assert "\t.space 4" in out.read_text()


def test_cli_object_passes_rewrite_their_file(tmp_path: Path) -> None:
    relocated = tmp_path / "r.o"
    relocated.write_bytes(
        obj(
            symbols=[synth.Sym("fn", 0, 16, 1, 2, ".text"), synth.Sym("ext", 0, 0, 1, 0, "UND")],
            relocations=[synth.Rel(".text", 0, 4, "ext")],
            words=[0x0C000123, 0, 0, 0],
        )
    )
    assert run("unreloc", str(relocated)) == 0
    assert Elf.parse(relocated.read_bytes()).relocations(section_of(relocated.read_bytes(), ".text")) == []
    cut = tmp_path / "c.o"
    cut.write_bytes(obj(32, name=".text.foo"))
    assert run("textcut", str(cut), "foo:16:bar") == 0
    assert section_of(cut.read_bytes(), ".text.bar").size == 16
    trimmed = tmp_path / "t.o"
    trimmed.write_bytes(obj(16, words=[1, 0, 0, 0]))
    assert run("trim-text", str(trimmed), "0x4") == 0
    assert section_of(trimmed.read_bytes(), ".text").size == 4
    (tmp_path / "raw.o").write_bytes(obj(words=[9, 9, 9, 9]))
    (tmp_path / "match.o").write_bytes(obj(words=[1, 2, 3, 4]))
    picked = tmp_path / "out.o"
    args = (str(tmp_path / "raw.o"), str(tmp_path / "match.o"), str(picked), "--ld", "ld")
    assert run("nm-pick", *args) == 0
    assert picked.read_bytes() == (tmp_path / "raw.o").read_bytes()


def test_cli_a_foreign_object_is_one_clean_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "bad.o").write_bytes(b"x" * 100)
    assert run("unreloc", str(tmp_path / "bad.o")) == 1
    assert "is not a 32-bit big-endian ELF object" in capsys.readouterr().err


def test_cli_dependency_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("src").mkdir()
    Path("src/a.c").write_text('INCLUDE_ASM("seg", func1);\n')
    Path("asm/us/nonmatchings/seg").mkdir(parents=True)
    Path("asm/us/nonmatchings/seg/func1.s").write_text("")
    assert run("asm-deps", "--asm-root", "asm", "--build", "build", "--sources", "src", "--out", "asm.deps", "us") == 0
    assert Path("asm.deps").read_text() == "build/us/src/a.c.o: asm/us/nonmatchings/seg/func1.s\n"
    assert "asm-deps: 1 rules written to asm.deps" in capsys.readouterr().out
    assert run("keep-dates", "--asm-root", "asm", "--build", "build", "save", "us") == 0
    assert run("keep-dates", "--asm-root", "asm", "--build", "build", "restore", "us") == 0
    sweep_folder = Path("build/us")
    sweep_folder.mkdir(parents=True, exist_ok=True)
    (sweep_folder / "x.d").write_text("build/us/x.i: src/a.c\n")
    (sweep_folder / "x.i.ok").write_text("")
    sweep.record("build", "build/us/x.i.ok", [])
    assert run("stamp-sweep", "--build", "build", "us") == 0
    Path("src/a.c").write_text('INCLUDE_ASM("seg", func1);\n// edited\n')
    assert run("stamp-sweep", "--build", "build", "us") == 0
    assert "1 outputs made from other bytes" in capsys.readouterr().out


def test_cli_preprocess_runs_the_tool_after_the_stamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    cpp = tool(tmp_path / "cpp", "import sys\nsys.stdout.write(' '.join(sys.argv[1:]) + '\\n')\n")
    Path("build/us").mkdir(parents=True)
    Path("build/us/y.d").write_text("build/us/y.i: y.c\n")
    Path("y.c").write_text("int y;\n")
    assert (
        run("preprocess", "--build", "build", "--flags=-O1", "--preprocessor", cpp, "build/us/y.i.ok", "-DX", "y.c")
        == 0
    )
    assert Path("build/us/y.i").read_text() == "-DX y.c\n"


def test_cli_data_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    splat = tmp_path / "splat.yaml"
    splat.write_text("  - [0x0, data, a]\n  - [0x8]\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.s").write_text("dlabel only\n/* 0 00000000 */ .word 0\n")
    (tmp_path / "rom.bin").write_bytes(bytes(range(16)))
    assert (
        run("fill-data", "--data", str(tmp_path / "data"), "--rom", str(tmp_path / "rom.bin"), "--splat", str(splat))
        == 0
    )
    assert "fill-data: 1 data files rewritten" in capsys.readouterr().out
    listing = tmp_path / "symbol_addrs.txt"
    listing.write_text(SYMBOLS)
    assert run("splat-check", str(listing)) == 1
    assert "inner at 0x80000110 is inside big at 0x80000100" in capsys.readouterr().out
    listing.write_text("only = 0x80000100; // size:4\n")
    assert run("splat-check", str(listing)) == 0
