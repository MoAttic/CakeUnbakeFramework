"""The C language plugin on a fake console."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import FakeConsole

from cakeunbake.plugin import PluginError
from cakeunbake.project import Toolchain
from cakeunbake_c import plugin as c


def test_c_owns_its_suffixes() -> None:
    assert c.owns("a.c") and c.owns("A.H") and not c.owns("a.cpp")
    assert c.is_header("a.h") and not c.is_header("a.c")


def test_c_builds_with_cc_the_target_flags_and_cflags() -> None:
    toolchain = Toolchain(family="toycc", cc=("cc",), cflags=("-O2",), cxx=("c++",))
    argv = c.argv(FakeConsole(), toolchain, Path("a.c"), Path("a.o"), [Path("include")])
    assert argv == ["cc", "-mtoy", "-O2", "-Iinclude", "-c", "a.c", "-o", "a.o"]


def test_c_without_a_compiler_fails_fast() -> None:
    with pytest.raises(PluginError, match="no C compiler"):
        c.argv(FakeConsole(), Toolchain(family="toycc"), Path("a.c"), Path("a.o"), [])
