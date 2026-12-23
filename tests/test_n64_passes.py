"""The `cakeunbake n64` build passes, each on small synthetic input made in memory."""

from __future__ import annotations

import os
import shutil
import stat
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import synth

from cakeunbake.binary.elf import Elf
from cakeunbake.cli import main
from cakeunbake.plugin import PluginError
from cakeunbake.plugins.n64 import data, deps, objects, text

OLD = 10**18
A, X = synth.SHF_ALLOC, synth.SHF_EXEC


def tool(path: Path, body: str) -> str:
    """A small executable script that stands in for an external tool."""
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def obj(
    text_size: int = 16,
    *,
    name: str = ".text",
    words: list[int] | None = None,
    symbols: list[synth.Sym] | None = None,
    relocations: list[synth.Rel] | None = None,
    extra: list[synth.Sec] | None = None,
) -> bytes:
    body = struct.pack(">" + "I" * (text_size // 4), *(words or [0x24020000 + i for i in range(text_size // 4)]))
    return synth.build_elf(
        synth.ElfSpec(
            little=False,
            relocatable=True,
            sections=[synth.Sec(name, flags=A | X, data=body), *(extra or [])],
            symbols=symbols if symbols is not None else [synth.Sym("fn", 0, text_size, 1, 2, name)],
            relocations=relocations or [],
        )
    )


def section_of(raw: bytes, name: str):  # type: ignore[no-untyped-def]
    found = Elf.parse(raw).section(name)
    assert found is not None, name
    return found


# hilo_hazard and strip_align


def test_hilo_hazard_pads_an_adjacent_read_and_write() -> None:
    source = "\tmfhi\t$2\n\tmult\t$3,$4\n"
    assert text.hilo_hazard(source) == "\tmfhi\t$2\n\tnop\n\tnop\n\tmult\t$3,$4\n"
    assert text.hilo_hazard("\tmflo\t$2\n\tmtlo\t$3\n") == "\tmflo\t$2\n\tnop\n\tnop\n\tmtlo\t$3\n"


def test_hilo_hazard_leaves_a_gap_noreorder_and_three_operand_mult_alone() -> None:
    gap = "\tmfhi\t$2\n\taddu\t$5,$5,$5\n\tmult\t$3,$4\n"
    assert text.hilo_hazard(gap) == gap
    frozen = "\t.set\tnoreorder\n\tmfhi\t$2\n\tmult\t$3,$4\n\t.set\treorder\n"
    assert text.hilo_hazard(frozen) == frozen
    three = "\tmflo\t$2\n\tdiv\t$3,$4,$5\n"
    assert text.hilo_hazard(three) == three


def test_strip_align_drops_alignment_off_the_boundary_and_unaligns_words() -> None:
    source = ".data\n.align 3\n.word 1\n.half 2\n"
    assert text.strip_align(source, 4, []) == ".data\n.word 1\n.half 2\n"
    assert text.strip_align(source, 1, []) == ".data\n.4byte 1\n.2byte 2\n"
    assert text.strip_align(source, 0, []) == source
    assert text.strip_align(".text\n.align 3\n", 1, []) == ".text\n.align 3\n"


def test_strip_align_limits_itself_to_named_sections() -> None:
    source = ".data\n.align 3\n.section .rdata\n.align 3\n.word 1\n"
    assert text.strip_align(source, 1, ["rdata"]) == ".data\n.align 3\n.section .rdata\n.4byte 1\n"


# fsplit


def test_fsplit_gives_functions_and_globals_their_own_sections() -> None:
    source = '.section .func_a,"ax",@progbits\nfunc_a:\n\tjr\t$31\n.section .rdata\nmsg:\n\t.asciz "hi"\n'
    assert text.fsplit(source, {}) == (
        '.section\t.text.func_a,"ax",@progbits\nfunc_a:\n\tjr\t$31\n'
        '.section\t.rdata.msg,"a",@progbits\nmsg:\n\t.asciz "hi"\n'
    )


def test_fsplit_hands_a_pool_to_the_function_whose_code_names_it() -> None:
    source = (
        '.section .func_a,"ax",@progbits\nfunc_a:\n\tlui\t$2,%hi(.LC0)\n'
        ".section .rdata\n.LC0:\n\t.word 1\n\t.align 3\n\t.double 2\n"
    )
    out = text.fsplit(source, {})
    assert '.section\t.rdata.literals_func_a,"a",@progbits' in out
    assert "\t.weak __align8_literals_func_a" not in out
    first_aligned = '.section .f,"ax"\nf:\n\tla\t$2,.LC1\n.section .rdata\n.LC1:\n\t.align 3\n\t.double 2\n'
    assert "\t.weak __align8_literals_f\n\t.set __align8_literals_f, 0" in text.fsplit(first_aligned, {})


def test_fsplit_spells_out_the_pad_of_a_block_the_image_holds_off_an_eight() -> None:
    source = '.section .f,"ax"\nf:\n\tjr\t$31\n.section .rdata\nbig:\n\t.word 1\n\t.align 3\n\t.word 2\n'
    out = text.fsplit(source, {"big": 0})
    assert "\t.space 4" in out and ".align 3" not in out
    untouched = text.fsplit(source, {})
    assert ".align 3" in untouched and ".space" not in untouched


def test_fsplit_splits_a_data_block_at_each_source_global() -> None:
    source = '.section .f,"ax"\nf:\n\tjr\t$31\n.data\nfirst:\n\t.word 1\nsecond:\n\t.word 2\n'
    out = text.fsplit(source, {})
    assert '.section\t.data.first,"aw",@progbits\nfirst:' in out
    assert '.section\t.data.second,"aw",@progbits\nsecond:' in out


# objects


def test_unrelocate_zeroes_each_field_and_empties_the_relocation_sections() -> None:
    raw = obj(
        words=[0x0C000123, 0x3C020001, 0xDEADBEEF, 0],
        symbols=[synth.Sym("fn", 0, 16, 1, 2, ".text"), synth.Sym("ext", 0, 0, 1, 0, "UND")],
        relocations=[synth.Rel(".text", 0, 4, "ext"), synth.Rel(".text", 4, 5, "ext"), synth.Rel(".text", 8, 2, "ext")],
    )
    out = objects.unrelocate(raw, "x.o")
    elf = Elf.parse(out)
    words = struct.unpack(">4I", elf.section_bytes(section_of(out, ".text")))
    assert words == (0x0C000000, 0x3C020000, 0, 0)
    assert elf.relocations(section_of(out, ".text")) == []


def test_unrelocate_refuses_an_unknown_relocation_and_a_foreign_file() -> None:
    raw = obj(
        symbols=[synth.Sym("fn", 0, 16, 1, 2, ".text"), synth.Sym("ext", 0, 0, 1, 0, "UND")],
        relocations=[synth.Rel(".text", 0, 3, "ext")],
    )
    with pytest.raises(PluginError, match="relocation type 3"):
        objects.unrelocate(raw, "x.o")
    with pytest.raises(PluginError, match="not a 32-bit big-endian ELF"):
        objects.unrelocate(b"not an object at all" * 5, "x.o")


def test_unrelocate_stops_loading_read_only_data() -> None:
    raw = obj(extra=[synth.Sec(".rodata", flags=A, data=bytes(8))])
    assert section_of(raw, ".rodata").loaded
    assert not section_of(objects.unrelocate(raw, "x.o"), ".rodata").loaded


def test_textcut_moves_the_tail_and_its_symbols_to_a_new_section() -> None:
    raw = obj(
        32,
        name=".text.foo",
        symbols=[synth.Sym("fn_a", 0, 16, 1, 2, ".text.foo"), synth.Sym("fn_b", 20, 12, 1, 2, ".text.foo")],
    )
    out = objects.textcut(raw, "x.o", ["foo:16:bar"])
    elf = Elf.parse(out)
    assert section_of(out, ".text.foo").size == 16 and section_of(out, ".text.bar").size == 16
    found = {s.name: s for s in elf.symbols()}
    assert (found["fn_a"].section, found["fn_a"].value) == (".text.foo", 0)
    assert (found["fn_b"].section, found["fn_b"].value) == (".text.bar", 4)
    assert elf.section_bytes(section_of(out, ".text.bar")) == elf.section_bytes(section_of(raw, ".text.foo"))[16:]


def test_textcut_refuses_what_it_cannot_cut() -> None:
    raw = obj(32, name=".text.foo")
    with pytest.raises(PluginError, match=r"no section \.text\.nope"):
        objects.textcut(raw, "x.o", ["nope:8:x"])
    with pytest.raises(PluginError, match="not more than the cut"):
        objects.textcut(raw, "x.o", ["foo:32:x"])
    held = obj(
        32,
        name=".text.foo",
        symbols=[synth.Sym("fn", 0, 32, 1, 2, ".text.foo"), synth.Sym("ext", 0, 0, 1, 0, "UND")],
        relocations=[synth.Rel(".text.foo", 0, 4, "ext")],
    )
    with pytest.raises(PluginError, match="still has relocations"):
        objects.textcut(held, "x.o", ["foo:8:x"])


def test_trim_text_cuts_only_zero_tails() -> None:
    zero_tail = obj(16, words=[1, 2, 0, 0])
    assert section_of(objects.trim_text(zero_tail, "x.o", 8), ".text").size == 8
    assert section_of(objects.trim_text(zero_tail, "x.o", 16), ".text").size == 16
    full = obj(16, words=[1, 2, 3, 4])
    assert objects.trim_text(full, "x.o", 8) == full


def pick(tmp_path: Path, draft: bytes, matching: bytes, ld: str = "unused") -> tuple[str, Path]:
    (tmp_path / "raw.o").write_bytes(draft)
    (tmp_path / "match.o").write_bytes(matching)
    out = tmp_path / "pick.o"
    verdict = objects.nm_pick(str(tmp_path / "raw.o"), str(tmp_path / "match.o"), str(out), ld)
    assert (tmp_path / "pick.o.pick").read_text() == verdict + "\n"
    return verdict, out


def test_nm_pick_takes_a_draft_of_the_same_shape(tmp_path: Path) -> None:
    matching = obj(words=[1, 2, 3, 4])
    verdict, out = pick(tmp_path, obj(words=[5, 6, 7, 8]), matching)
    assert verdict.startswith("draft ") and out.read_bytes() == obj(words=[5, 6, 7, 8])
    verdict, out = pick(tmp_path, matching, matching)
    assert verdict.startswith("same ") and out.read_bytes() == matching


def test_nm_pick_leaves_out_a_draft_that_grows_or_names_a_new_symbol(tmp_path: Path) -> None:
    matching = obj(16)
    verdict, out = pick(tmp_path, obj(32), matching)
    assert verdict.startswith("left-out .text:16->32") and out.read_bytes() == matching
    stranger = obj(
        16,
        symbols=[synth.Sym("fn", 0, 16, 1, 2, ".text"), synth.Sym("extra", 0, 0, 1, 0, "UND")],
        relocations=[synth.Rel(".text", 0, 4, "extra")],
    )
    verdict, out = pick(tmp_path, stranger, matching)
    assert verdict.startswith("left-out undefined extra") and out.read_bytes() == matching


def test_nm_pick_pads_a_shorter_draft_through_the_linker(tmp_path: Path) -> None:
    ld = tool(
        tmp_path / "ld", "import shutil, sys\nshutil.copyfile(sys.argv[-1], sys.argv[sys.argv.index('-o') + 1])\n"
    )
    verdict, out = pick(tmp_path, obj(8, symbols=[synth.Sym("fn", 0, 8, 1, 2, ".text")]), obj(16), ld)
    assert verdict.startswith("draft-padded 8 bytes, ") and out.exists()


@pytest.mark.skipif(shutil.which("mips-linux-gnu-ld") is None, reason="needs the MIPS GNU linker")
def test_nm_pick_pads_a_shorter_draft_with_the_real_linker(tmp_path: Path) -> None:
    verdict, out = pick(tmp_path, obj(8, symbols=[synth.Sym("fn", 0, 8, 1, 2, ".text")]), obj(16), "mips-linux-gnu-ld")
    assert verdict.startswith("draft-padded 8 bytes, ")
    assert section_of(out.read_bytes(), ".text").size == 16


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


# dependency bookkeeping


def test_asm_deps_ties_an_object_to_the_extracted_files_it_names(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.c").write_text('INCLUDE_ASM("seg", func1);\nINCLUDE_DATA("seg", table1);\nINCLUDE_ASM("seg", gone);\n')
    for folder, name in (("nonmatchings", "func1"), ("data", "table1")):
        path = tmp_path / "asm" / "us" / folder / "seg" / f"{name}.s"
        path.parent.mkdir(parents=True)
        path.write_text("")
    out = tmp_path / "asm.deps"
    count = deps.asm_deps(str(tmp_path / "asm"), "build", [str(source)], str(out), ["us", "eu"])
    first = f"{tmp_path}/asm/us/nonmatchings/seg/func1.s"
    second = f"{tmp_path}/asm/us/data/seg/table1.s"
    assert count == 1
    assert out.read_text() == f"build/us/{source}/a.c.o: {first} {second}\n"


def test_keep_dates_restores_unchanged_files_and_dates_a_lost_dependency_long_ago(tmp_path: Path) -> None:
    root = tmp_path / "asm" / "us"
    root.mkdir(parents=True)
    keep, change, lost = root / "keep.s", root / "change.s", root / "lost.s"
    for path in (keep, change, lost):
        path.write_text("one")
        os.utime(path, ns=(OLD, OLD))
    stamp = root / ".extracted"
    stamp.write_text("")
    os.utime(stamp, ns=(OLD, OLD))
    build = tmp_path / "build"
    build.mkdir()
    objectfile = build / "x.o"
    objectfile.write_text("")
    (build / "asm.deps").write_text(f"{objectfile}: {lost}\n")
    deps.keep_dates(str(tmp_path / "asm"), str(build), "save", "us")
    for path in (keep, change):
        path.write_text("one" if path is keep else "two")
    stamp.write_text("again")
    lost.unlink()
    deps.keep_dates(str(tmp_path / "asm"), str(build), "restore", "us")
    assert keep.stat().st_mtime_ns == OLD
    assert change.stat().st_mtime_ns != OLD
    assert stamp.stat().st_mtime_ns == OLD
    assert objectfile.stat().st_mtime_ns == deps.LONG_AGO
    assert not (build / ".extract-dates-us.json").exists()


def test_keep_dates_lets_a_changed_include_remake_the_stamp(tmp_path: Path) -> None:
    root = tmp_path / "asm" / "us"
    (root / "include").mkdir(parents=True)
    header = root / "include" / "m.inc"
    header.write_text("one")
    stamp = root / ".extracted"
    stamp.write_text("")
    os.utime(stamp, ns=(OLD, OLD))
    build = tmp_path / "build"
    deps.keep_dates(str(tmp_path / "asm"), str(build), "save", "us")
    header.write_text("two")
    stamp.write_text("again")
    deps.keep_dates(str(tmp_path / "asm"), str(build), "restore", "us")
    assert stamp.stat().st_mtime_ns != OLD


def sweep_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    monkeypatch.chdir(tmp_path)
    Path("src").mkdir()
    source, header = Path("src/x.c"), Path("src/x.h")
    source.write_text("int x;\n")
    header.write_text("#define X 1\n")
    folder = Path("build/us")
    folder.mkdir(parents=True)
    (folder / "x.d").write_text("build/us/x.i: src/x.c src/x.h\n")
    stamp = folder / "x.i.ok"
    stamp.write_text("")
    (folder / "x.o").write_text("")
    return source, header, stamp


def test_stamp_sweep_dates_a_stamp_made_from_other_bytes_long_ago(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, header, stamp = sweep_tree(tmp_path, monkeypatch)
    deps.record("build", str(stamp), [])
    assert deps.stamp_sweep("build", ["us"]) == 0
    assert deps.stamp_sweep("build", ["us"]) == 0
    header.write_text("#define X 22222\n")
    assert deps.stamp_sweep("build", ["us"]) == 1
    assert stamp.stat().st_mtime_ns == deps.LONG_AGO
    assert source.read_text() == "int x;\n"


def test_stamp_sweep_folds_in_a_stamp_rebuilt_since(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, header, stamp = sweep_tree(tmp_path, monkeypatch)
    assert deps.stamp_sweep("build", ["us"]) == 0
    header.write_text("#define X 22222\n")
    stamp.write_text("rebuilt")
    deps.record("build", str(stamp), [])
    assert deps.stamp_sweep("build", ["us"]) == 0
    assert stamp.stat().st_mtime_ns != deps.LONG_AGO


def test_stamp_sweep_drops_an_object_made_from_other_extracted_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, stamp = sweep_tree(tmp_path, monkeypatch)
    extracted = Path("asm/us/f.s")
    extracted.parent.mkdir(parents=True)
    extracted.write_text("one")
    Path("build/asm.deps").write_text(f"build/us/x.o: {extracted}\n")
    assert deps.stamp_sweep("build", ["us"]) == 0
    extracted.write_text("two two")
    assert deps.stamp_sweep("build", ["us"]) == 1
    assert not Path("build/us/x.o").exists() and stamp.exists()


def test_preprocess_settles_the_text_beside_its_stamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    cpp = tool(tmp_path / "cpp", "import sys\nsys.stdout.write(sys.argv[1] + '\\n')\n")
    key = tool(tmp_path / "key", "import sys\nprint(len(open(sys.argv[1]).read().split()))\n")
    stamp = "build/us/x.i.ok"
    Path("build/us").mkdir(parents=True)
    Path("build/us/x.d").write_text("build/us/x.i: x.c\n")
    Path("x.c").write_text("int a;\n")
    assert deps.preprocess("build", stamp, "-O2", "", cpp, ["int a;"]) == 0
    text_path = Path("build/us/x.i")
    assert text_path.read_text() == "int a;\n" and Path(stamp + ".flags").read_text() == "-O2\n"
    assert "x.i.ok" in Path("build/.inputs.log").read_text()
    os.utime(text_path, ns=(OLD, OLD))
    assert deps.preprocess("build", stamp, "-O2", key, cpp, ["int   b;"]) == 0
    assert text_path.read_text() == "int   b;\n" and text_path.stat().st_mtime_ns == OLD
    assert deps.preprocess("build", stamp, "-O2", key, cpp, ["long d e;"]) == 0
    assert text_path.read_text() == "long d e;\n" and text_path.stat().st_mtime_ns != OLD
    os.utime(text_path, ns=(OLD, OLD))
    assert deps.preprocess("build", stamp, "-O2", "", cpp, ["int d;"]) == 0
    assert text_path.stat().st_mtime_ns != OLD
    failing = tool(tmp_path / "bad", "import sys\nsys.exit(3)\n")
    assert deps.preprocess("build", stamp, "-O2", "", failing, []) == 3


# data files and symbol lists


def test_fill_data_rewrites_a_data_file_as_its_image_slice(tmp_path: Path) -> None:
    splat = tmp_path / "splat.yaml"
    splat.write_text("segments:\n  - [0x0, data, a]\n  - [0x10, rodata, b]\n  - [0x20]\n")
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "a.s").write_text(
        '.include "macro.inc"\ndlabel first\n/* 0 00000000 */ .word 0\ndlabel second\n/* 8 00000008 */ .word 0\n'
    )
    rom = tmp_path / "rom.bin"
    rom.write_bytes(bytes(range(0x40)))
    assert data.fill_data(folder, rom, splat) == 1
    row = "    .byte " + ", ".join(f"0x{b:02X}" for b in range(8))
    tail = "    .byte " + ", ".join(f"0x{b:02X}" for b in range(8, 16))
    assert (folder / "a.s").read_text() == f'.include "macro.inc"\ndlabel first\n{row}\ndlabel second\n{tail}\n'


SYMBOLS = """big = 0x80000100; // size:0x20 segment:main
inner = 0x80000110; // size:4 segment:main
apart = 0x80000110; // size:4 segment:other
past = 0x80000120; // size:4 segment:main
skipped = 0x80000118; // ignore:true segment:main
fixed = 0x80000118; // absolute:true segment:main

"""


def test_splat_check_reports_a_symbol_that_starts_inside_another(tmp_path: Path) -> None:
    path = tmp_path / "symbol_addrs.txt"
    path.write_text(SYMBOLS)
    found = list(data.splat_check([path]))
    assert [(o.symbol.name, o.owner.name) for o in found] == [("inner", "big")]
    assert found[0].text() == f"{path}:2: inner at 0x80000110 is inside big at 0x80000100 in {path}:1"


def test_splat_check_keeps_different_address_mappings_apart(tmp_path: Path) -> None:
    path = tmp_path / "symbol_addrs.txt"
    path.write_text("a = 0x80000100; // size:0x20 rom:0x1000\nb = 0x80000110; // size:4 rom:0x9000\n")
    assert list(data.splat_check([path])) == []


def test_splat_check_refuses_a_line_it_cannot_read(tmp_path: Path) -> None:
    path = tmp_path / "symbol_addrs.txt"
    path.write_text("what is this\n")
    with pytest.raises(PluginError, match=r"symbol_addrs\.txt:1: invalid symbol definition"):
        list(data.splat_check([path]))


# the subcommands


def run(*argv: str) -> int:
    return main(["n64", *argv])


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
    deps.record("build", "build/us/x.i.ok", [])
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
    symbols = tmp_path / "symbol_addrs.txt"
    symbols.write_text(SYMBOLS)
    assert run("splat-check", str(symbols)) == 1
    assert "inner at 0x80000110 is inside big at 0x80000100" in capsys.readouterr().out
    symbols.write_text("only = 0x80000100; // size:4\n")
    assert run("splat-check", str(symbols)) == 0
