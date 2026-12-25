"""The console plugin seam.

A console plugin holds only what one console makes different: how a dump unpacks into a program, the ABI, the
flags of each compiler family and of the assembler, the names of the console SDK and the hash of record.
Everything else (the dig, the map, the split, the build, the proof, the recipes and the guardrails) is the core.

The core ships no console. A package adds one under the entry point group `cakeunbake.consoles`, as a
`ConsolePlugin` instance named like its entry point. A name that repeats or a broken entry point fails fast.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    import argparse

    from cakeunbake.dig.base import Reader
    from cakeunbake.language import LanguagePlugin
    from cakeunbake.program import Program
    from cakeunbake.project import Toolchain, Version

GROUP = "cakeunbake.consoles"


class PluginError(ValueError):
    """A plugin that cannot be found, or a dump or a build a plugin refuses."""


@dataclass(frozen=True)
class Abi:
    name: str
    processor: str
    little: bool
    pointer_bits: int
    register_bits: int


@dataclass(frozen=True)
class Library:
    """One library of a console SDK: the clean folder its units go to, and how its names and paths read."""

    folder: str
    names: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    path_marks: tuple[str, ...] = ()

    def owns_name(self, name: str) -> bool:
        return name in self.names or any(re.match(p, name) for p in self.patterns)

    def owns_path(self, path: str) -> bool:
        return any(mark in path for mark in self.path_marks)


class ConsolePlugin:
    """The base every console plugin extends. Subclasses set the class fields and implement `unpack` and `header`.

    `report_kind` names the cart kind of the progress report: empty for a cartridge, `disc` for a program read
    from a disc.
    """

    name = ""
    title = ""
    hash_algorithm = "sha256"
    abi = Abi("", "", True, 32, 32)
    families: ClassVar[dict[str, tuple[str, ...]]] = {}
    asflags: tuple[str, ...] = ()
    libraries: tuple[Library, ...] = ()
    report_kind = ""

    def unpack(self, dump: bytes, version: Version) -> Program:
        raise NotImplementedError

    def header(self, version: Version, program: Program, title: str) -> dict[str, Any]:
        """The header block of the image for the progress cart: its byte count under `bytes` and its parsed
        fields, never its bytes. `title` is the project title, for an image that names no title of its own."""
        raise PluginError(f"the {self.name} plugin writes no report header")

    def readers(self) -> list[Reader]:
        """Dig readers that only this console needs, run after the core readers."""
        return []

    def digest(self, data: bytes) -> str:
        return hashlib.new(self.hash_algorithm, data).hexdigest()

    def image_name(self, version: Version, program: Program) -> str:
        """The file name of the rebuilt image under `build/<version>/`."""
        return f"{version.name}.bin"

    def target_compile_flags(self, toolchain: Toolchain) -> tuple[str, ...]:
        """The flags that make the compiler family of the project build for this console."""
        flags = self.families.get(toolchain.family)
        if flags is None:
            known = ", ".join(sorted(self.families)) or "none"
            raise PluginError(
                f"the {self.name} console knows no compiler family {toolchain.family!r}: set [toolchain] family "
                f"to one of {known}"
            )
        return flags

    def target_assemble_flags(self, toolchain: Toolchain) -> tuple[str, ...]:
        """The flags that make the assembler of the project build for this console."""
        return self.asflags

    def supports_language(self, lang: LanguagePlugin) -> bool:
        """True unless this console cannot build units of `lang`."""
        return True

    def register_cli(self, subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
        """Add the subcommands of this console to the `cakeunbake` command. A console has none by default."""

    def library_of_name(self, name: str) -> str | None:
        """The SDK folder a function of this name belongs to, or None for a game function."""
        return next((lib.folder for lib in self.libraries if lib.owns_name(name)), None)

    def library_of_path(self, path: str) -> str | None:
        """The clean path a library unit takes in the tree, or None for game source."""
        clean = path.replace("\\", "/")
        for lib in self.libraries:
            if lib.owns_path(clean):
                mark = next(m for m in lib.path_marks if m in clean)
                rest = clean.split(mark, 1)[1]
                while rest.startswith(("../", "./", "/")):
                    rest = rest.split("/", 1)[1]
                return f"{lib.folder}/{rest}"
        return None


def registry() -> tuple[ConsolePlugin, ...]:
    """Every installed console, by name."""
    found: dict[str, ConsolePlugin] = {}
    for ep in sorted(entry_points(group=GROUP), key=lambda e: e.name):
        loaded = ep.load()
        if not isinstance(loaded, ConsolePlugin):
            raise PluginError(f"the entry point {ep.name} of {GROUP} is not a ConsolePlugin instance")
        if loaded.name != ep.name:
            raise PluginError(f"the entry point {ep.name} of {GROUP} loads a console named {loaded.name}")
        if ep.name in found:
            raise PluginError(f"the console name {ep.name} is claimed twice")
        found[ep.name] = loaded
    return tuple(found.values())


def available() -> list[str]:
    return [console.name for console in registry()]


def load(name: str) -> ConsolePlugin:
    for console in registry():
        if console.name == name:
            return console
    installed = ", ".join(available()) or "none"
    raise PluginError(f"no console named {name}: the installed console plugins are {installed}")


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def c_identifier(name: str) -> bool:
    return bool(_IDENT.match(name))
