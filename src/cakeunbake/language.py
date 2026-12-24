"""The language plugin seam, beside the console plugin seam.

A console plugin holds what one console makes different. A language plugin holds what one source language makes
different: the suffixes it owns, which of them are headers, and how a unit of it is built for a console. The
Console x Language matrix that `cakeunbake plugins` prints is every console against every language.

Built in: `c`, `cpp` and `asm`. A package adds a language under the entry point group `cakeunbake.languages`, as
a `LanguagePlugin` instance. A name that repeats, or a suffix that two languages claim, fails fast.
"""

from __future__ import annotations

import functools
from collections.abc import Sequence
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING

from cakeunbake.plugin import PluginError

if TYPE_CHECKING:
    from cakeunbake.plugin import Plugin
    from cakeunbake.project import Toolchain

GROUP = "cakeunbake.languages"


def _lower(suffixes: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(s.lower() for s in suffixes)


class LanguagePlugin:
    """The base every language plugin extends. Subclasses set the class fields and implement `argv`.

    `name` is the key of the entry point, `title` is how reports and the matrix write the language, `suffixes` is
    every file suffix the language owns and `headers` is the subset that holds declarations only. Suffixes match in
    any letter case, so `PADS.H` is a C header.
    """

    name = ""
    title = ""
    suffixes: tuple[str, ...] = ()
    headers: tuple[str, ...] = ()

    def owns(self, path: str) -> bool:
        return path.lower().endswith(_lower(self.suffixes))

    def is_header(self, path: str) -> bool:
        return path.lower().endswith(_lower(self.headers))

    def argv(
        self, console: Plugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        """The command that builds one unit of this language for `console`."""
        raise NotImplementedError

    def supported_by(self, console: Plugin) -> bool:
        """True when the console builds at least one suffix of this language."""
        return any(s in console.source_suffixes for s in self.suffixes)


class CLanguage(LanguagePlugin):
    name = "c"
    title = "C"
    suffixes = (".c", ".h")
    headers = (".h",)

    def argv(
        self, console: Plugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        return console.compile_argv(toolchain, source, output, includes, cxx=False)


class CxxLanguage(LanguagePlugin):
    name = "cpp"
    title = "C++"
    suffixes = (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx")
    headers = (".hpp", ".hh", ".hxx")

    def argv(
        self, console: Plugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        return console.compile_argv(toolchain, source, output, includes, cxx=True)


class AsmLanguage(LanguagePlugin):
    name = "asm"
    title = "ASM"
    suffixes = (".s", ".S", ".asm", ".inc")

    def argv(
        self, console: Plugin, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]
    ) -> list[str]:
        return console.assemble_argv(toolchain, source, output, includes)


C = CLanguage()
CPP = CxxLanguage()
ASM = AsmLanguage()
BUILTIN: tuple[LanguagePlugin, ...] = (C, CPP, ASM)


@functools.cache
def registry() -> tuple[LanguagePlugin, ...]:
    """Every language: c, cpp and asm, then the entry points by name. `registry.cache_clear()` rereads them.

    The package declares its own three under the entry point group too. An entry point that loads the very same
    instance as a built in one is that declaration, and any other entry point that repeats a name fails fast.
    """
    found: list[LanguagePlugin] = list(BUILTIN)
    for ep in sorted(entry_points(group=GROUP), key=lambda e: e.name):
        loaded = ep.load()
        if not isinstance(loaded, LanguagePlugin):
            raise PluginError(f"the entry point {ep.name} of {GROUP} is not a LanguagePlugin instance")
        if loaded.name != ep.name:
            raise PluginError(f"the entry point {ep.name} of {GROUP} loads a language named {loaded.name}")
        if any(loaded is built for built in BUILTIN):
            continue
        found.append(loaded)
    owner: dict[str, str] = {}
    names: set[str] = set()
    for lang in found:
        if not lang.name or not lang.title or not lang.suffixes:
            raise PluginError(f"the language {lang.name or lang.title!r} needs a name, a title and suffixes")
        if lang.name in names:
            raise PluginError(f"the language name {lang.name} is claimed twice")
        names.add(lang.name)
        for suffix in lang.suffixes:
            holder = owner.setdefault(suffix.lower(), lang.name)
            if holder != lang.name:
                raise PluginError(f"the suffix {suffix} is claimed by both {holder} and {lang.name}")
    return tuple(found)


def available() -> list[str]:
    return [lang.name for lang in registry()]


def load(name: str) -> LanguagePlugin:
    for lang in registry():
        if lang.name == name:
            return lang
    raise PluginError(f"no language named {name}: the languages are {', '.join(available())}")


def for_path(path: str) -> LanguagePlugin | None:
    """The language that owns the suffix of this path, or None for any other file."""
    return next((lang for lang in registry() if lang.owns(path)), None)


def title_of(path: str) -> str:
    """The title of the language of this path, or an empty string for any other file."""
    found = for_path(path)
    return found.title if found else ""


def is_header(path: str) -> bool:
    found = for_path(path)
    return found.is_header(path) if found else False


def header_suffixes() -> tuple[str, ...]:
    """Every header suffix of every language."""
    return tuple(s for lang in registry() for s in lang.headers)


def matrix(consoles: Sequence[Plugin]) -> list[str]:
    """The Console x Language matrix as aligned text lines: one row per console, one column per language."""
    langs = registry()
    head = ["Console", "Title", "ABI", "Hash", *(lang.title for lang in langs)]
    rows = [
        [
            c.name,
            c.title,
            f"{c.abi.processor} {c.abi.name}",
            c.hash_algorithm,
            *("yes" if lang.supported_by(c) else "no" for lang in langs),
        ]
        for c in consoles
    ]
    widths = [max(len(r[i]) for r in [head, *rows]) for i in range(len(head))]
    table = [head, *rows]
    out = ["Console x Language", ""]
    out += ["  ".join(cell.ljust(w) for cell, w in zip(r, widths, strict=True)).rstrip() for r in table]
    out += ["", "Languages:"]
    out += [f"  {lang.name}: {lang.title}, suffixes {' '.join(lang.suffixes)}" for lang in langs]
    return out
