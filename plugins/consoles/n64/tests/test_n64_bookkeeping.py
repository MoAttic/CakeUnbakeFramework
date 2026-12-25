"""The file date passes: assembly deps, kept dates, the stamp sweep and preprocess."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from n64_objects import OLD, tool

from cakeunbake_n64 import dates, deps, preprocess, sweep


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
    dates.keep_dates(str(tmp_path / "asm"), str(build), "save", "us")
    keep.write_text("one")
    change.write_text("two")
    stamp.write_text("again")
    lost.unlink()
    dates.keep_dates(str(tmp_path / "asm"), str(build), "restore", "us")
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
    dates.keep_dates(str(tmp_path / "asm"), str(build), "save", "us")
    header.write_text("two")
    stamp.write_text("again")
    dates.keep_dates(str(tmp_path / "asm"), str(build), "restore", "us")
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
    sweep.record("build", str(stamp), [])
    assert sweep.stamp_sweep("build", ["us"]) == 0
    assert sweep.stamp_sweep("build", ["us"]) == 0
    header.write_text("#define X 22222\n")
    assert sweep.stamp_sweep("build", ["us"]) == 1
    assert stamp.stat().st_mtime_ns == deps.LONG_AGO
    assert source.read_text() == "int x;\n"


def test_stamp_sweep_folds_in_a_stamp_rebuilt_since(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, header, stamp = sweep_tree(tmp_path, monkeypatch)
    assert sweep.stamp_sweep("build", ["us"]) == 0
    header.write_text("#define X 22222\n")
    stamp.write_text("rebuilt")
    sweep.record("build", str(stamp), [])
    assert sweep.stamp_sweep("build", ["us"]) == 0
    assert stamp.stat().st_mtime_ns != deps.LONG_AGO


def test_stamp_sweep_drops_an_object_made_from_other_extracted_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, stamp = sweep_tree(tmp_path, monkeypatch)
    extracted = Path("asm/us/f.s")
    extracted.parent.mkdir(parents=True)
    extracted.write_text("one")
    Path("build/asm.deps").write_text(f"build/us/x.o: {extracted}\n")
    assert sweep.stamp_sweep("build", ["us"]) == 0
    extracted.write_text("two two")
    assert sweep.stamp_sweep("build", ["us"]) == 1
    assert not Path("build/us/x.o").exists() and stamp.exists()


def test_preprocess_settles_the_text_beside_its_stamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    cpp = tool(tmp_path / "cpp", "import sys\nsys.stdout.write(sys.argv[1] + '\\n')\n")
    key = tool(tmp_path / "key", "import sys\nprint(len(open(sys.argv[1]).read().split()))\n")
    stamp = "build/us/x.i.ok"
    Path("build/us").mkdir(parents=True)
    Path("build/us/x.d").write_text("build/us/x.i: x.c\n")
    Path("x.c").write_text("int a;\n")
    assert preprocess.preprocess("build", stamp, "-O2", "", cpp, ["int a;"]) == 0
    text_path = Path("build/us/x.i")
    assert text_path.read_text() == "int a;\n" and Path(stamp + ".flags").read_text() == "-O2\n"
    assert "x.i.ok" in Path("build/.inputs.log").read_text()
    os.utime(text_path, ns=(OLD, OLD))
    assert preprocess.preprocess("build", stamp, "-O2", key, cpp, ["int   b;"]) == 0
    assert text_path.read_text() == "int   b;\n" and text_path.stat().st_mtime_ns == OLD
    assert preprocess.preprocess("build", stamp, "-O2", key, cpp, ["long d e;"]) == 0
    assert text_path.read_text() == "long d e;\n" and text_path.stat().st_mtime_ns != OLD
    os.utime(text_path, ns=(OLD, OLD))
    assert preprocess.preprocess("build", stamp, "-O2", "", cpp, ["int d;"]) == 0
    assert text_path.stat().st_mtime_ns != OLD
    failing = tool(tmp_path / "bad", "import sys\nsys.exit(3)\n")
    assert preprocess.preprocess("build", stamp, "-O2", "", failing, []) == 3
