"""The C++ language plugin: C++ units and headers, built by the C++ compiler of the project and by no other."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from cakeunbake.language import LanguagePlugin
from cakeunbake.plugin import ConsolePlugin, PluginError
from cakeunbake.project import Toolchain


class CxxLanguage(LanguagePlugin):
    name = "cpp"
    title = "C++"
    dialect = "c++"
    suffixes = (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx")
    headers = (".hpp", ".hh", ".hxx")

    def argv(
        self, console: ConsolePlugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        self.require_support(console)
        if not toolchain.cxx:
            raise PluginError("the project names no C++ compiler: set [toolchain] cxx in cakeunbake.toml")
        flags = (*console.target_compile_flags(toolchain), *toolchain.cxxflags, *(f"-I{p}" for p in includes))
        return [*toolchain.cxx, *flags, "-c", str(source), "-o", str(output)]


plugin = CxxLanguage()
