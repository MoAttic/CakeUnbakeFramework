"""Every installed console against every installed language, through the entry points."""

from __future__ import annotations

from pathlib import Path

import pytest

from cakeunbake import language, plugin
from cakeunbake.cli import main
from cakeunbake.project import Toolchain

FAMILY = {"n64": "gcc", "ps2": "ee-gcc"}
TARGET = {
    "n64": ("-G0", "-mips3", "-mgp32", "-mfp32", "-EB", "-mabi=32", "-fno-PIC", "-mno-abicalls"),
    "ps2": ("-G0", "-EL", "-mips3", "-mcpu=r5900", "-mabi=eabi"),
}
ASSEMBLE = {
    "n64": ("-EB", "-march=vr4300", "-mabi=32", "-G0", "--no-pad-sections"),
    "ps2": ("-EL", "-march=r5900", "-mabi=eabi", "-G0", "--no-pad-sections"),
}


def toolchain(console: str) -> Toolchain:
    return Toolchain(
        family=FAMILY[console],
        cc=("cc",),
        cflags=("-O2",),
        cxx=("c++",),
        cxxflags=("-fno-rtti",),
        assembler=("as",),
        asflags=("-W",),
    )


def expected(console: str, lang: str) -> list[str]:
    if lang == "asm":
        return ["as", *ASSEMBLE[console], "-W", "-Iinclude", "-o", "unit.o", "unit.s"]
    compiler, extra, source = ("cc", "-O2", "unit.c") if lang == "c" else ("c++", "-fno-rtti", "unit.cpp")
    return [compiler, *TARGET[console], extra, "-Iinclude", "-c", source, "-o", "unit.o"]


def test_the_shipped_plugins_are_installed() -> None:
    assert plugin.available() == ["n64", "ps2"]
    assert language.available() == ["asm", "c", "cpp"]


@pytest.mark.parametrize("lang", ["c", "cpp", "asm"])
@pytest.mark.parametrize("console", ["n64", "ps2"])
def test_a_console_builds_a_language(console: str, lang: str) -> None:
    chosen, found = plugin.load(console), language.load(lang)
    assert chosen.supports_language(found)
    source = Path({"c": "unit.c", "cpp": "unit.cpp", "asm": "unit.s"}[lang])
    argv = found.argv(chosen, toolchain(console), source, Path("unit.o"), [Path("include")])
    assert argv == expected(console, lang)


@pytest.mark.parametrize(
    ("path", "title"),
    [("a.c", "C"), ("A.H", "C"), ("a.cpp", "C++"), ("a.HH", "C++"), ("a.S", "ASM"), ("a.vcl", "ASM"), ("a.md", "")],
)
def test_the_shipped_languages_own_their_suffixes(path: str, title: str) -> None:
    assert language.title_of(path) == title


def test_the_matrix_says_yes_for_all_six_pairs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plugins"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[2].split()[-3:] == ["ASM", "C", "C++"]
    rows = {line.split()[0]: line.split()[-3:] for line in lines[3:5]}
    assert rows == {"n64": ["yes"] * 3, "ps2": ["yes"] * 3}
