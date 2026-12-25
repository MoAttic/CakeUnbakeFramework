"""The C++ language plugin on a fake console."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import FakeConsole

from cakeunbake.plugin import PluginError
from cakeunbake.project import Toolchain
from cakeunbake_cpp import plugin as cpp


def test_cpp_owns_its_suffixes() -> None:
    assert all(cpp.owns(f"a{s}") for s in (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"))
    assert cpp.is_header("A.HPP") and not cpp.is_header("a.cpp") and not cpp.owns("a.h")


def test_cpp_builds_with_cxx_the_target_flags_and_cxxflags() -> None:
    toolchain = Toolchain(family="toycc", cc=("cc",), cxx=("c++",), cxxflags=("-fno-rtti",))
    argv = cpp.argv(FakeConsole(), toolchain, Path("a.cpp"), Path("a.o"), [Path("include")])
    assert argv == ["c++", "-mtoy", "-fno-rtti", "-Iinclude", "-c", "a.cpp", "-o", "a.o"]


def test_cpp_never_falls_back_to_the_c_compiler() -> None:
    with pytest.raises(PluginError, match=r"no C\+\+ compiler"):
        cpp.argv(FakeConsole(), Toolchain(family="toycc", cc=("cc",)), Path("a.cpp"), Path("a.o"), [])
