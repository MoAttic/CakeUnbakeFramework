"""The assembly language plugin: boot blocks, startup units, microcode and units not yet recreated."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from cakeunbake.language import LanguagePlugin
from cakeunbake.plugin import ConsolePlugin, PluginError
from cakeunbake.project import Toolchain


class AsmLanguage(LanguagePlugin):
    name = "asm"
    title = "ASM"
    dialect = "asm"
    suffixes = (".s", ".S", ".asm", ".inc", ".dsm", ".vsm", ".vcl")

    def argv(
        self, console: ConsolePlugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        self.require_support(console)
        if not toolchain.assembler:
            raise PluginError("the project names no assembler: set [toolchain] as in cakeunbake.toml")
        flags = (*console.target_assemble_flags(toolchain), *toolchain.asflags, *(f"-I{p}" for p in includes))
        return [*toolchain.assembler, *flags, "-o", str(output), str(source)]


plugin = AsmLanguage()
