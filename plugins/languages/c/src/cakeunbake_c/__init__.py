"""The C language plugin: C units and headers, built by the C compiler of the project."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from cakeunbake.language import LanguagePlugin
from cakeunbake.plugin import ConsolePlugin, PluginError
from cakeunbake.project import Toolchain


class CLanguage(LanguagePlugin):
    name = "c"
    title = "C"
    dialect = "c"
    suffixes = (".c", ".h")
    headers = (".h",)

    def argv(
        self, console: ConsolePlugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        self.require_support(console)
        if not toolchain.cc:
            raise PluginError("the project names no C compiler: set [toolchain] cc in cakeunbake.toml")
        flags = (*console.target_compile_flags(toolchain), *toolchain.cflags, *(f"-I{p}" for p in includes))
        return [*toolchain.cc, *flags, "-c", str(source), "-o", str(output)]


plugin = CLanguage()
