"""A console and a language that exist only in the tests, and a way to install nothing but them."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

import pytest

from cakeunbake import language, plugin
from cakeunbake.language import LanguagePlugin
from cakeunbake.plugin import Abi, ConsolePlugin
from cakeunbake.project import Toolchain


class FakeConsole(ConsolePlugin):
    name = "toy"
    title = "Toy Box"
    abi = Abi("plain", "toy1", True, 32, 32)
    families: ClassVar[dict[str, tuple[str, ...]]] = {"toycc": ("-mtoy",)}
    asflags = ("-mtoyas",)


class Zig(LanguagePlugin):
    name = "zig"
    title = "Zig"
    dialect = "other"
    suffixes = (".zig", ".zi")
    headers = (".zi",)

    def argv(
        self, console: ConsolePlugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        self.require_support(console)
        return [*toolchain.cc, *console.target_compile_flags(toolchain), str(source), str(output)]


class FakeEntry:
    def __init__(self, name: str, value: object) -> None:
        self.name = name
        self._value = value

    def load(self) -> object:
        return self._value


def install(
    monkeypatch: pytest.MonkeyPatch, consoles: Sequence[FakeEntry] = (), languages: Sequence[FakeEntry] = ()
) -> None:
    """Make these entry points the only installed plugins."""
    groups = {plugin.GROUP: list(consoles), language.GROUP: list(languages)}
    for module in (plugin, language):
        monkeypatch.setattr(module, "entry_points", lambda group: groups[group])
    language.registry.cache_clear()
