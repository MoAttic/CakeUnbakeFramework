"""The assembly language plugin on a fake console."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import FakeConsole

from cakeunbake.plugin import PluginError
from cakeunbake.project import Toolchain
from cakeunbake_asm import plugin as asm


def test_asm_owns_its_suffixes() -> None:
    assert all(asm.owns(f"a{s}") for s in (".s", ".S", ".asm", ".inc", ".dsm", ".vsm", ".vcl"))
    assert not asm.owns("a.c") and not asm.is_header("a.inc")


def test_asm_assembles_with_the_assembler_flags() -> None:
    toolchain = Toolchain(assembler=("as",), asflags=("-W",))
    argv = asm.argv(FakeConsole(), toolchain, Path("a.s"), Path("a.o"), [Path("include")])
    assert argv == ["as", "-mtoyas", "-W", "-Iinclude", "-o", "a.o", "a.s"]


def test_asm_without_an_assembler_fails_fast() -> None:
    with pytest.raises(PluginError, match="no assembler"):
        asm.argv(FakeConsole(), Toolchain(), Path("a.s"), Path("a.o"), [])
